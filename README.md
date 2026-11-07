# Paralax Outreach OS

Multi-agent, evidence-led outreach system: one Direction Brief → research → one-to-one messages on email, WhatsApp and LinkedIn → booked meetings. Twelve agents, one orchestrator, safety gates enforced in code.

- Context and settled decisions: [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md)
- 7-day build plan: [docs/BUILD_PLAN_7_DAYS.md](docs/BUILD_PLAN_7_DAYS.md)
- Week-1 design spec: [docs/specs/](docs/specs/)
- Runbook: [docs/runbook.md](docs/runbook.md)

## Quick start (laptop)

```bash
uv sync
cp .env.example .env   # then fill in values yourself; never commit .env
uv run paralax migrate
uv run paralax seed-admin
uv run paralax web       # http://localhost:8000
uv run paralax worker    # in a second terminal
```

Tests: `uv run pytest` (the `tests/guardrails` suite must always pass).
