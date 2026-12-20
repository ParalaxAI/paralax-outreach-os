# Runbook

Updated every day of the build. Commands assume the repo root and `uv` on PATH.

## Setup (laptop)

1. Copy `.env.example` to `.env` and fill it in yourself; never paste secrets in chat.
   - `SECRET_KEY` and `SUPPRESSION_SALT`: generate each with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. **Never change `SUPPRESSION_SALT` after the first suppression is added.** Changing it would un-suppress everyone.
   - `ADMIN_EMAIL` / `ADMIN_PASSWORD`: the first dashboard login.
   - `ALERT_GMAIL_USER` / `ALERT_GMAIL_APP_PASSWORD` / `ALERT_RECIPIENTS`: critical alert emails. Use a Gmail account with 2-step verification, then create an app password under Google Account → Security → App passwords. This must never be a cold-sending account.
2. `uv sync`
3. `uv run paralax migrate`
4. `uv run paralax seed-admin`

## Run

| Process | Command | Notes |
|---|---|---|
| Dashboard | `uv run paralax web` | http://localhost:8000 |
| Worker | `uv run paralax worker` | runs jobs; can run more than one on Postgres, only one on SQLite |
| Scheduler | `uv run paralax scheduler` | reaps leases, watchdog, heartbeats; one active instance |

Keep the laptop awake while campaigns run. After a sleep the scheduler resumes pacing; it never bursts to catch up.

## Run WAHA locally (WhatsApp)

WhatsApp goes through WAHA, a self-hosted WhatsApp server in Docker (owner decision 10 Nov 2026). LinkedIn stays on Unipile.

1. **Keys** (in `.env` only, never anywhere else): fill the "WhatsApp (WAHA)" block from `.env.example`.
   - `WAHA_API_KEY`, `WAHA_DASHBOARD_PASSWORD`, `WAHA_WEBHOOK_SECRET`: each a long random string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - `WAHA_DASHBOARD_USERNAME`: any name (default `paralax`).
   - `WAHA_BASE_URL=http://localhost:3000`, `WAHA_ENGINE=GOWS`. `WAHA_WEBHOOK_URL` can stay empty locally (default `http://host.docker.internal:8000/webhooks/waha`).
   - `PARALAX_NEVER_SEND_FROM`: the DubiCars number (E.164, comma-separated if more). Paralax refuses to connect or send from these.
2. **Start:** `uv run paralax waha up`. The image is pinned (`devlikeapro/waha:gows-2026.10.1`), the port is bound to 127.0.0.1 only, and the API key plus the dashboard/Swagger login are on.
3. **Check:** `uv run paralax waha status` shows the container state, whether the API answers with our key, and each session's status. It prints no secrets.
4. **Connect a number:** start the dashboard (`uv run paralax web`), then as an admin go to Accounts → **Connect a WhatsApp number**. Enter whose number it is, the number, and either "Sends messages" or "Only checks numbers". Scan the QR code with that phone (WhatsApp → Settings → Linked devices → Link a device). When it says Connected, the chats already on the number are recorded as not ours and are never answered. Wait 24 hours before the first outreach.
5. **Stop:** `uv run paralax waha down`. The WhatsApp logins stay in the Docker volume `paralax_waha_sessions`. Never delete that volume unless you mean to unlink every number.

What happens automatically:
- Replies arrive by webhook at `POST /webhooks/waha`. Each delivery must be HMAC-signed with `WAHA_WEBHOOK_SECRET`; anything else is rejected. Polling every minute stays on as a fallback, and a message is never stored twice.
- If a number gets logged out or needs the QR code again (`SCAN_QR_CODE`, `FAILED`, `STOPPED`), it is paused and you get a critical alert. Reconnect it from the Accounts page. It resumes by itself once WhatsApp is connected again.
- If WhatsApp limits new chats (WAHA's "reach-out timelock"), that number starts no new chats until the limit ends, replies still go out, and you get a warning. Don't restart, log out or re-link the number: that doesn't lift the limit.
- Nothing is ever sent from a number in `PARALAX_NEVER_SEND_FROM`, or from a "checks numbers only" number.

## Safety

- **Stop everything now:** Dashboard → Home → engage the **global kill switch**. All sends are blocked at the gate; jobs stay queued.
- **Someone asks to stop:** add them on Dashboard → Suppression (email, phone, LinkedIn, domain or company). It takes effect on every channel immediately. Inbound "STOP" does this automatically.
- **Guardrail suite:** `uv run pytest -m guardrail tests/guardrails`. It must be green before any real send.

## Alerts

Critical alerts are shown on the dashboard banner and emailed:
- worker down
- stale code version
- sending paused
- account banned, suspended or at risk

An alert that keeps happening is grouped; it isn't re-emailed. Resolve it on Dashboard → Alerts.

## Tests

- `uv run pytest`: everything except `@live`
- `uv run pytest -m guardrail`: the locked safety rules only

## Demo and agent evals

- **Demo database:** `uv run paralax demo-seed` builds `var/demo.db` (separate from the real DB). It contains the full Day-1 story: a returned brief, approvals, three leads through every state, and a blocked send after STOP. View it with `uv run paralax web --database-url sqlite:///var/demo.db`. Login: `demo@paralax.local` / `demo-password` (demo DB only).
- **Agent eval:** `uv run paralax eval <agent> [--cases cw-001,cw-002] [--json]` runs the agent's research-built test set (`src/paralax/agents/<agent>/testset/`), applies the hard checks plus the LLM judge, and records an `EvalRun`. Live jobs only run for agents whose active playbook version has a passing eval for the current model config.
- **Knowledge bases:** `src/paralax/agents/<agent>/playbook/` (PLAYBOOK.md with cited rules, SOURCES.md, CHANGELOG.md), plus `defaults.yaml`, `examples/` and `testset/`. Editing any of these creates a new playbook version, which must pass its eval again.

## LLM

The provider chain comes from `.env`: `LLM_CHAIN=openai,gemini,anthropic` by default. Override models per tier with `LLM_MODEL_STRONG_OPENAI`, `LLM_MODEL_FAST_OPENAI`, and so on. A provider without a key is skipped. Spend is metered in `adapter_calls`; there's an alert at 80% of the monthly cap and a hard stop at 100%.

## CI (GitHub Actions)

Enabled 9 Nov 2026: `.github/workflows/ci.yml` runs on every push and pull request. It runs a gitleaks secrets scan, ruff, the guardrail suite, the full test suite, and an Alembic upgrade + drift check.

## Operating it day to day (laptop, no server)
Start (three terminals): `uv run --no-sync paralax web --port 8000`, `... paralax worker`, `... paralax scheduler`.
The demo (fictional dealers) is separate: `paralax demo-whatsapp prepare`, then `paralax web --database-url sqlite:///var/demo_wa.db --port 8001` and `paralax demo-whatsapp run`.

| Job | Command |
|---|---|
| Is anything held back? | `paralax go-live status`; the Home page shows a "Testing mode" chip while it is on |
| Hold everything (testing mode) | `paralax go-live hold` (going live is only possible on Home, typing GO LIVE) |
| Real mystery-shop pilot: see or raise the cap | `paralax mystery-pilot --campaign <id> [--cap 12]` (switch it on per campaign on the campaign page) |
| Test message to your own phone | `paralax whatsapp-test send --kind outreach` then `paralax whatsapp-test replies` |
| Ask for approval of the mystery-shop scripts | `paralax enquiry-scripts` (then approve on Approvals, Enquiry scripts) |
| Real-model test of one agent | `paralax eval <agent>` (use a scratch database: set `DATABASE_URL=sqlite:///var/eval_scratch.db` and run `paralax migrate` first, so the worker is not blocked) |
| Back up the database | `paralax backup` (verified copy in `var/backups`, newest 14 kept) |

**Daily backup on Windows:** Task Scheduler, daily, action `uv run --no-sync paralax backup` in the project folder.
**Restore:** stop the web, worker and scheduler; copy the chosen file from `var/backups` over `var/paralax.db`; start them again.

**After a crash or power cut:** start the three processes again. Jobs that were running are picked up once their lease expires.
A message that was being sent at the moment of the crash is never sent twice: if the provider cannot confirm it, it is
marked "unknown" and a person gets a "check this send" task. (Covered by tests, including a worker killed mid-send in a
WhatsApp campaign.)

**Not done yet (Day 7, waiting on you):** the server, HTTPS and Postgres (use `pg_dump` for backups there); the Google Sheets
export (waits for your sheet); the Explee connector (waits for its key).

## Send-only LinkedIn campaigns (owner, 10 Dec 2026)
"Just send LinkedIn connection requests" replaces the laptop sender. No research, no brief, no drafts: your list,
your notes, your pace. Decision record: `docs/decisions/2026-12-10-send-only-campaigns.md`.

1. **Campaigns, New campaign:** choose "Just send LinkedIn connection requests".
2. **Edit settings:** the LinkedIn account, requests a day (1–25), days (weekends allowed), hours (inside
   08:00–21:00 Dubai; Friday stops at 11:30; never 1 January), the gap between requests (at least 3 minutes),
   an optional finish-by date, and the note template (`{First}`, `{Company}`; "Hey there" when the row is a company
   account). The page shows the projected finish date and, for a finish-by date, the requests a day it would need.
3. **Upload** a .csv, .xlsx or .zip (25 MB at most). Columns are matched loosely: LinkedIn URL, Name, Company,
   Title, Note, Order, Status (sent / skipped / connected), Sent at. Rows marked sent are recorded as already sent
   (they count towards the caps and are never asked again). Other files in a zip (.md, .txt, .pdf ...) are kept
   with the campaign; admins download them from the campaign page. **Preview** shows what would be added and every
   note that fails a check; **Add** adds them. Uploading the list again adds only the new people.
4. **Start** (tick the box) approves everything at once. Requests then go one at a time at your pace, top order
   first, at most one person per company a day; before each one the profile is checked (already connected, a
   request already waiting or no profile: skipped). Once someone at a company accepts or replies, the rest of
   that company is held.
5. **Pause / Resume** at any time. While the go-live hold is on (testing mode), nothing is sent and no profile is
   read: the page says so.

If LinkedIn refuses the account (401/403/404) the account and the campaign pause and a critical alert is raised.
When the same LinkedIn profile shows up as two accounts (for example after a new Unipile workspace), Connect
LinkedIn moves the old account to the new Unipile id; for rows that already exist twice use **Accounts, Merge
into...** (admins; type MERGE). The kept account keeps its history and its warm-up start date.

**Accepted requests and LinkedIn analytics (owner, 12 Dec 2026).** About every 2–3 hours (jittered, any time of
day) the scheduler's `linkedin.acceptance_poll` job lists, for each LinkedIn account used by an active or paused
send-only campaign, the requests still waiting and the account's recent connections (two cheap list calls, no
profile reads). Waiting = still waiting; gone from the waiting list and among the connections = **accepted** (with
the connection's own date) and the rest of that company is held at once; gone and not connected for 48 hours =
**withdrawn or declined**. Nothing runs while the go-live hold is on; a LinkedIn refusal pauses the account and
raises the usual critical alert. Messages after an accept are counted whoever sends them: a message typed on
LinkedIn itself is picked up by the chat poll (read-only) and marked "by a person". Open **LinkedIn analytics for
this campaign** from the campaign's At a glance block (or from Analytics with the campaign chosen): tiles, the
request-to-meeting funnel, day-by-day bars and a people table with a stage filter. Every signed-in user can look.

## Generation-first campaign workflow

See [workflow operation and release notes](runbook-workflow.md) for the new creator, project workspace,
snapshot/privacy behavior, optional paid bindings, migration checks and activation prerequisites.
