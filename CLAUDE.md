# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Paralax Outreach OS: a 12-agent, evidence-led B2B outreach system (UAE first, WhatsApp first; email and LinkedIn also built). One Direction Brief becomes research, per-company reports, one evidence-backed message per company, and booked meetings. Owner: Ronit.

**Read `docs/CONTEXT_2026-11-12.md` first when resuming work.** It has the current state, what is left, open owner decisions, and the owner's standing rules. Other sources of truth: `docs/PROJECT_CONTEXT.md` (settled decisions, don't re-argue them), `docs/decisions/`, `docs/runbook.md`, `docs/compliance/UAE_PACK.md`. The SOP (V3) defines what each agent does. If the code and the SOP disagree, follow the SOP and flag the conflict.

## Commands

Python >= 3.13 (CI uses 3.14), managed with `uv`. The owner's machine runs `uv run --no-sync ...` because a running server locks the `paralax` executable.

```bash
uv sync                                   # install (CI: uv sync --locked)
uv run ruff check src tests               # lint (line length 110; rules E,F,I,B,UP,S)
uv run pytest                             # everything except @live (addopts = -m 'not live')
uv run pytest -m guardrail tests/guardrails   # locked safety rules: must always pass
uv run pytest tests/unit/test_lead_states.py::test_happy_path_is_legal   # single test
uv run pytest -m live tests/live          # opt-in: hits real external services
uv run alembic upgrade head && uv run alembic check       # CI migration check (no model/migration drift)
uv run alembic revision --autogenerate -m "slug"          # new migration (src/paralax/db/migrations/versions)
```

App processes (`paralax` = `src/paralax/cli.py`; run `uv run paralax -h` for every subcommand):

```bash
uv run paralax migrate && uv run paralax seed-admin
uv run paralax web          # dashboard, http://localhost:8000 (--port, --database-url)
uv run paralax worker       # job worker (only one on SQLite)
uv run paralax scheduler    # lease reaper, watchdog, heartbeats, pacing (one instance)
uv run paralax eval <agent> [--cases id1,id2] [--json]   # real-model eval of one agent
uv run paralax demo-seed    # demo DB at var/demo.db (login demo@paralax.local / demo-password)
uv run paralax waha up|status|down                         # local WhatsApp server (Docker)
```

Run real-model evals **one agent at a time** (parallel runs hit OpenAI rate limits) and on a scratch DB (`DATABASE_URL=sqlite:///var/eval_scratch.db`, `paralax migrate` first) so the worker isn't locked.

CI (`.github/workflows/ci.yml`): gitleaks, ruff, the guardrail suite, the full suite, then migrations plus `alembic check`. Say "all tests pass" only when CI is green after the push.

## Architecture

The code lives in `src/paralax/`. There is no agent framework: the orchestrator is our own DB job queue plus a lead-state machine.

**Agent contract (`agents/base.py`, `agents/registry.py`).** An agent reads through `AgentContext` and returns an `AgentResult`. It never writes. The orchestrator is the single writer: `apply_result` applies the result inside the job's transaction. `@register_agent("name")` also registers the job handler for job kind `agent.<name>`. The handler loads the knowledge base, builds the LLM client and the effective defaults, and enforces the **qualification gate**: a live job fails `Permanent("agent not qualified")` unless the agent's active playbook version has a passing `EvalRun` for the current model config. Exception: while the go-live hold (testing mode) is on, `training.is_qualified` returns True, so unqualified agents still run; going live makes the gate strict again. `mode: dry_run` skips the gate and writes nothing. When an agent wants to depart from a default, it returns a `ProposedDecision`, which becomes a Gate 4 human approval. The job then parks on `decision:<id>`.

**Each agent folder (`agents/<name>/`)** follows the same layout:
- `agent.py`: registration and input shapes. The LLM does judgement only; scoring, thresholds and rules are deterministic code over `defaults.yaml`.
- `engine.py`
- `persist.py`: an after-run hook that writes domain rows idempotently and enqueues the next pipeline step in the same transaction.
- `checks.py`: hard checks registered for the eval harness.
- `acceptance.py`: the handover check the next agent applies.
- `kpis.py`
- The knowledge base: `playbook/PLAYBOOK.md` (rule blocks `### XX-001 · name` with Rule/Why/Source/Check), `SOURCES.md`, `CHANGELOG.md`, `defaults.yaml` (keys marked LOCKED can't be changed by agents), `examples/good|bad/`, and `testset/cases/*.yaml` with `rubric.yaml` and `pass.yaml`.

Parsing is in `agents/knowledge.py`. **Editing any knowledge-base file creates a new playbook version (content hash), which must pass its eval again** before the agent runs live.

**Training (`training/`).** `harness.py` runs an agent over its test set in dry-run mode with fake adapters, then hard checks (`hard_checks.py`), then the LLM judge (`judge.py`), and stores an `EvalRun`. Owner pass rule: at least 90% of cases pass, judge mean >= 4.0, hard checks 100%, and the judge runs 3 times per case with the lower median counting. A run over a subset of cases is `partial` and never qualifies the agent.

**Pipeline (`orchestrator/pipeline.py`).** Its module docstring is the map of the whole campaign flow:

research plan → Market Mapper → Qualifier → Proxy Researcher → Report Builder → Gate 2 target-list approval → Buyer Mapper/Contact Finder → Person Profiler → Copywriter drafts → Gate 3 sample approval → `message.send` → later waves.

An unqualified agent is skipped with a fallback, and the reason is recorded as a `pipeline.agent_skipped` event, so a campaign never stalls. `settings.pipeline_mode == "stub"` keeps the Day-1 demo pipeline.

**Jobs.**
- `orchestrator/queue.py`: a durable queue with idempotency keys, leases plus a reaper, and backoff. Claiming is atomic on both SQLite and Postgres.
- `orchestrator/handlers.py`: `@handler("kind")`. Handlers write only through `ctx.session`. Code that must commit on its own (the outbox) uses `ctx.factory`. On SQLite, call it before writing through `session`, or the two transactions deadlock.

**Sending.**
- `orchestrator/gates/runner.py` runs **all 9 send gates** (approvals, dnc, evidence, health, target, content, decisions, compliance, campaign_options) inside the send transaction. They never short-circuit, and any exception counts as a block.
- `orchestrator/outbox.py` records intent, then the provider call, then the result, each in its own transaction. An attempt that may have reached the provider (`intent`/`sent`/`unknown`) is never resent: after a crash it becomes `unknown`, and a human gets a task.
- Account pools, warm-up and the LinkedIn budget are also in `orchestrator/`.

**Testing mode / sandbox.**
- The go-live hold is kill-switch scope `go_live_hold`.
- In testing mode, `orchestrator/sandbox.py` delivers WhatsApp sends to the owner's test phone only (`OWNER_TEST_WHATSAPP`), with a `[TEST, not sent to …]` prefix.
- Only an admin can go live, by typing GO LIVE on the Home page. Never add another path to go live (`paralax go-live` deliberately supports only `status|hold`).

**Adapters (`adapters/`).**
- Capabilities (`capabilities/*.py`, Protocols) map to implementations (`impl/*.py`). Each implementation calls `register_impl` on import.
- `registry.get_adapter` resolves in this order: an explicit implementation, then campaign `adapter_bindings` rows, then global rows, then `DEFAULTS`. A missing key raises `AdapterNotConfigured`, and the next candidate is tried.
- With `PARALAX_ENV=test` the default is `fake`, except `contact_vendor` and `booking`, which must be bound explicitly.
- Contract tests live in `tests/contract/`.

**LLM (`llm/client.py`).**
- `complete_json` validates the reply against a pydantic schema.
- It works through the provider chain `LLM_CHAIN` (default openai → gemini → anthropic) and skips a provider that has no key. The eval judge uses its own `LLM_JUDGE_CHAIN` (`llm/config.py`).
- Calls are metered in `adapter_calls`, with a monthly budget hard stop.
- Prompts are never logged.
- Tests use `FakeLLM` (`llm/fake.py`): canned responses by task name.

**Data.**
- SQLAlchemy 2 models are in `db/models/`, and migrations are in `db/migrations/versions/` (ruff ignores them).
- `db/events.py` holds the append-only event log (`record_event`) and the **single write path for lead state: `transition_lead`**. Legal transitions are in `domain/lead_states.py`.
- All datetimes are tz-aware UTC from an injected `Clock` (`core/clock.py`; tests use `FrozenClock`, which defaults to Mon 9 Nov 2026 08:00 UTC).
- SQLite (`var/paralax.db`) for now. The code must stay Postgres-compatible.

**Web.**
- FastAPI and Jinja templates live in `web/` (`routes/`, `templates/`, `static/`).
- Business logic belongs in `services/`, not in routes.
- Home is the office (`services/office.py`, `templates/home.html`, `static/office/`): agents as employees in three teams, a 3D view (vendored three.js 0.170.0, render on demand) over a server-rendered flat fallback, and a half-page panel per agent (`/office/agent/<name>`, or `/?agent=<name>`). Today's Home content (GO LIVE, emergency stop, health) sits in its Control desk. The CSP is `'self'` only: no inline scripts or styles, no CDNs. Design: `docs/superpowers/specs/2026-11-12-office-home-design.md`.

**Tests.**
- Every test gets a fresh SQLite file with `Base.metadata.create_all` (`tests/conftest.py`).
- Agent tests (`tests/agents/<name>/`) build their scenario in `world.py`, with DB rows, fake adapters and a `FakeLLM`.
- `tests/e2e/` runs whole campaign days.

## Rules that must not be broken

These rules are enforced in code, and the guardrail tests lock them:
- Evidence only: every claim cites a stored finding.
- Do-not-contact applies on every channel immediately.
- Agents never negotiate, pay, book or visit, and they say they are automated if asked.
- Every send is inside 08:00–21:00 Dubai time, whatever a campaign sets (UAE law). STOP is honoured at any hour.
- Any platform warning pauses the account (LinkedIn: the founder's permanent account). No LinkedIn profile reads in testing mode. The WhatsApp 24-hour wait after a number (re)connects stays. LinkedIn's own reported limits still apply.
- No time promises ("today") in automated drafts.
- Never send from numbers in `PARALAX_NEVER_SEND_FROM`.

Sending limits are owner settings, not locked rules (owner, 12 Dec 2026; `docs/decisions/2026-12-12-campaign-limits.md`). They are read only through `services/campaign_limits.py` and edited in the campaign builder's "Sending limits" card. Account settings (one set per account, shared by every campaign on it): mode warm-up or full sending, daily actions, LinkedIn invitations a day / a week / waiting, profile reads a day and per company, WhatsApp new chats a day, email per inbox a day, the shortest gap between sends. Campaign settings: days and hours per channel, gaps, WhatsApp messages per person, unanswered messages. Counts are shared across campaigns. Unset values are today's defaults, which are also the guardrail tests' pins:
- First messages Mon–Fri 09:00–18:00 Dubai (Friday before 11:30); replies 09:00–21:00; email also at the weekend 09:00–18:00. A send-only LinkedIn campaign keeps its own days and hours and 1 January off.
- WhatsApp: 1 message a day and 2 a week per recipient; a new number warms up.
- LinkedIn: 25 invitations a day, 80 a week, 150 pending; one unanswered message; a warm-up for a new account; actions paced minutes apart; profile reads weekdays 09:00–18:00, 50 a day, 3 people per company a day.
- Email: an inbox waits for its warm-up date; its daily figure as set when connected.
Above a known platform danger line the page warns and still saves. Volume raises are no longer Gate 4 decisions (the owner's value is the raise); throttles and rests after a platform problem still hold the lower number.

Rules for working in this repo:
- **Never change test cases or test data to make a case pass.** Only the owner may do that. Fix the agent, or raise the mismatch with the owner as a decision.
- Never delete files; archive them instead. Secrets go only in `.env` (see `.env.example`), never in code, logs or chat. `SUPPRESSION_SALT` must never change once suppressions exist.
- Declare new dependencies in `pyproject.toml`.
- Production runs on a Hostinger VPS (https://paralaxai.tech, Docker Compose in `deploy/server/`). Deploy with `sh deploy/server/push-update.sh` after committing to `main`; the runbook is `deploy/server/README.md`. A fresh database has no go-live hold: engage it (`paralax go-live hold`) before anything else.
- After a build day, update `docs/status/status.html` and republish it to the same artifact URL (listed in the context file).
- Shell heredocs corrupt `\b` and `\n` inside strings. Write source that has regexes or escapes with the Write/Edit tools. `tests/unit/test_no_control_characters.py` guards this.
