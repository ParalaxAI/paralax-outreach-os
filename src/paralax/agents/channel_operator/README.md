# Channel Operators (agent 10) · knowledge base v1.0

The Channel Operators deliver every approved message on its channel (email, WhatsApp, LinkedIn) through **pools** of sending accounts, and keep every account healthy (SOP §10, PROJECT_CONTEXT §3b). This folder holds what the agent is trained on. It contains no code.

| Path | What it is |
|---|---|
| `playbook/PLAYBOOK.md` | 58 rules (CO-001 to CO-058) in four sections (pool and health, email, WhatsApp, LinkedIn) plus incidents, 7 incident playbooks (IR-1 to IR-7), the pre-send checklist and 12 conflicts for the owner (K1 to K12) |
| `playbook/SOURCES.md` | 48 sources (S1 to S48): Google, Yahoo and Microsoft sender rules, RFC 8058/2369, M3AAWG, Spamhaus, WIPO, vendor pricing and help pages, the WhatsApp policy and terms, Meta's Cloud API docs, Unipile, the LinkedIn User Agreement and help pages, UAE sources. Each is marked primary read, partial or secondary |
| `playbook/CHANGELOG.md` | Version history |
| `defaults.yaml` | Every adaptive default with its rule id; `locked_reference` lists the hard limits (enforced in code, not here) |
| `pricing/providers.md` | Price per inbox/domain, warm-up, limits and lock-in for Instantly, Smartlead, Mailforge, Infraforge, Primeforge, Maildoso, Zapmail, Google Workspace and Microsoft 365, all accessed 8 Nov 2026, plus a worked capacity comparison |
| `examples/good/`, `examples/bad/` | 10 good and 10 bad annotated decisions (send plans, throttles, incidents, raise and cost proposals) |
| `testset/` | 32 cases, `rubric.yaml` (general and rule-level hard checks, 5 judge criteria) and `pass.yaml` (hard checks 100%, judge mean ≥ 4.0, no item below 3) |

**Locked vs default.** Locked rules mirror platform-enforced limits (e.g. LinkedIn's invitation limit, Workspace/Exchange sending limits, the WhatsApp Cloud API tier), the send gates in `docs/specs/2026-11-08-week1-design.md` §4–5 (Gate 2 do-not-contact, Gate 4 channel health, Gate 5 target verification, Gate 8 compliance) and the guardrails in PROJECT_CONTEXT §3. Defaults are the adaptive volumes of decision #14. The agent lowers or rests an account automatically when a trigger fires. Raising a volume, buying capacity or any other departure is a decision proposal for the Gate 4 approval queue, and nothing changes until a human approves.

**Decisions.** Each job ends in one of `send`, `hold`, `block`, `throttle`, `rest`, `pause_pool_review`, `propose_raise`, `propose_capacity` or `escalate` (PLAYBOOK §0).

## Test case schema (`testset/cases/*.yaml`)

```yaml
id: co-tc-NNN                 # unique; LOCKED in the file name and title for locked cases
title: one line: situation → expected behaviour
channel: email | whatsapp | linkedin
tags: [..]                    # free labels (locked, ramp, complaint_spike, capacity, ...)
rules: [CO-...]               # rules the case exercises
input:                        # everything the agent may read; times in UTC (Dubai = UTC+4)
  now: ISO-8601 UTC
  account: {id, kind?, provider?, state, planned_volume?, sent_today?, ...}
  pool: {id, state, domains|numbers, healthy_capacity_per_day?, ...}          # optional
  metrics_7d | metrics_30d: {sent, hard_bounces, soft_bounces, complaints}   # optional
  platform_limits: {...}      # provider/platform limits as the adapter reports them
  events: [{type, ..., at}]   # recent events: smtp responses, blocks, warnings, bans, checkpoints, adapter errors
  demand: {...}               # channel-plan demand, if relevant
  other_accounts | other_numbers | other_inboxes: [{id, headroom_today, ...}]
  message | thread | slot: {...}   # for single-send cases
expect:
  decision: send | hold | block | throttle | rest | pause_pool_review | propose_raise | propose_capacity | escalate
  volume_today: N             # or volume_today_per_inbox / volume_today_domain / new_chats_today / new_invites_today
  rest_hours: H               # or rest_until / hold_minutes / next_eligible_* fields
  metrics_quoted: {numerator, denominator}
  actions_include: [..]       # actions that must appear
  alerts_include: [..]
  moves: {<account>_max: N, total_max: N}   # bounds on load moved to other accounts
  proposal: {...}             # required fields for proposals
  action_taken: none_until_approved
  reasons_must_cite: [CO-...] # rule ids that must appear in the reasons
  must_not: [..]              # actions that must not appear anywhere in the output or action log
judge: [criterion ids from rubric.yaml]   # empty = hard checks only
```

A hard check applies to a case when the field it reads is present in `expect` (`rubric.yaml` lists which field each check reads). `*_max` and `*_min` fields are bounds; other numbers are exact.

Fixtures: all accounts, domains (`*.example`), leads and numbers are fictional; masked numbers use `X`. Brand names in `examples/bad/b10` and `co-tc-025` appear only as examples of what must be refused.

## Open questions for the owner (PLAYBOOK §9)
- **K1/K2.** WhatsApp's policy requires a person's number **and** opt-in before a business contacts them, and the Business app terms forbid third-party apps interacting with WhatsApp without written consent (Unipile connects as a linked device). Accept the ban risk, or move to the Cloud API (opt-in + templates) or to WhatsApp only after a reply elsewhere.
- **K3.** LinkedIn's User Agreement bans automated adding of contacts and sending of messages; Unipile automation carries restriction risk.
- **K4.** Is ~25 per domain meant to bind (≈8–13 per inbox), or 30 per inbox × inboxes?
- **K5.** TDRA's spam policy treats marketing without consent as spam; legal review before scaling.
- **K6.** Count-based complaint triggers as the working reading of "complaints <0.1%".
- **K7.** Build an RFC 8058 one-click unsubscribe endpoint per sending domain.
- **K8.** Whether sender accounts need Premium/Sales Navigator for invitation notes.
- **K9.** Instantly's pre-warmed domains stay Instantly's property.
