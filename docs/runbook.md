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

The workflow is kept at `ci/github-actions-ci.yml` because the GitHub CLI login lacks the `workflow` scope.
To enable it (one time):

1. `gh auth refresh -s workflow` (opens a browser sign-in)
2. `mkdir -p .github/workflows && git mv ci/github-actions-ci.yml .github/workflows/ci.yml`
3. Commit and push. CI then runs lint, the guardrail suite, all tests, the migration check and a gitleaks secrets scan on every push.
