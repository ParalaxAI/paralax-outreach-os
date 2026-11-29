# Channel Strategist playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it. A released version is never edited in place; add a new version. Changes happen one variable at a time and only on a trigger (a 200-send checkpoint, a health event, a KPI status change, a handover rejection by Agent 7, a legal or policy change), never on a calendar (PROJECT_CONTEXT #12).

## v1.4 · 30 Nov 2026 · forms and live chat follow the Copywriter's CW-008 v1.6

**Trigger.** Owner decision 30 Nov 2026 (P1 of the Copywriter research note): the channel table still said "ask for a hand-off" on forms and live chat, which the Copywriter's CW-008 stopped on 14 Nov.

- The channel table's forms-and-live-chat row now says: give the research and tease the result; ask for the right person only in a later message. No other rule, default, test case or threshold changed.

## v1.3 · 10 Nov 2026 · owner decisions L3, L5, L8 applied in the plan

**Trigger.** Owner decisions, part 7 (docs/decisions/2026-11-09-owner-decisions.md): L3 (Q3), L5 (Q5), L8.

- L5 (Q5): first messages may go to published business numbers **and** to the right people's personal mobiles. With `whatsapp_cold_first_touch` on, any verified WhatsApp number is plannable; a named person is reached on their own number first, a company-level contact on the number the company publishes. With the switch off, CS-002 still applies (owner switch B1, unchanged).
- L3 (Q3): no message of any kind on Saturday or Sunday. Every planned touch carries `not_before_date` (the first touch's date + its day offset, a weekend rolled to Monday) and a Mon-Fri window; first touches keep the Friday-before-11:30 rule (G6).
- L8: at most 1 WhatsApp a day and 2 a week per number. The sequence already caps WhatsApp at 2 unanswered (CS-018) on different days; a guardrail test now pins it.
- No rule text, default, test case or pass threshold changed.

## v1.2 · 10 Nov 2026 · rubric fix: the hard checks now actually run (builder)

**Trigger.** Building the agent (Day 5). The eval harness (`training/hard_checks.case_checks`) reads one list, `hard_checks`, and selects a check when one of its `reads` paths exists in the case. The v1.0 rubric had `general_checks` and `rule_checks` instead, and its `reads` values wrote `expect.` only on the first alternative (`"expect.meetings | sending_cost_usd | ..."`), so the harness would have selected almost nothing and a run could "pass" on three checks.

- `testset/rubric.yaml`: `general_checks` renamed `hard_checks`; every `reads` alternative now carries its `expect.` prefix; the 38 rule checks (C01-C39) moved into the same list with `reads: "input"` (every case has an input), matching the rubric's own text "each runs on every case". No check id, rule or `pass_if` changed meaning. The `judge` block is unchanged.
- No test case, default, rule text or pass threshold changed. The checks became stricter (they run), not looser.
- Code: `engine.py`, `cases.py`, `live.py`, `agent.py` (`plan_channels`), `checks.py`, `acceptance.py`, `kpis.py`, `persist.py`.

**Read of the test set while building (no contradiction needing a data change):** person channel lists (`person_channels`) are compared as sets; the order is judged (`channel_fit`). In cs-tc-009 the 19:30 slot breaks both the hours and the per-day limit; the expected reason `outside_hours` means hours are checked first, which the code does.

## v1.1 · 9 Nov 2026 · owner decision: one Sales Navigator account sends and reads

**Trigger.** Owner decision of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3, F2), which replaced Channel Operator CO-057.

- CS-038 (locked): plans use LinkedIn accounts within CO-057 v1.2 (one budget, Sales Navigator first, reads only for approved targets, at most 50 a day) and plan InMail only for Priority 1 people where a connection request isn't suitable (CO-056). Was: sender accounts only in send steps. Check `C38_sender_use` reworded.

## v1.0 · 9 Nov 2026 · first cited version (research sprint)

**Added**
- `PLAYBOOK.md`: 39 rules CS-001 to CS-039 in eight groups: inputs, switches and the handover contract (5); choosing channels (10); sequencing (7); volume (2); forecast and cost (4); test split (2); re-plan (5); compliance by channel (4). Also the channel-plan schema, the channel table with research added, a pre-handover checklist and conflicts K1–K7.
- `SOURCES.md`: 31 sources (S1–S31): 19 primary (8 internal, incl. our own computations S22), 3 partial, 7 secondary, 2 not verified. Channel prices and per-account limits are reused from the Channel Operator ([S4]), not duplicated.
- `defaults.yaml`: needs-detail map, calling pack and UAE call rules, form and tender rules, sequence defaults, volume formula, funnel priors (low/base/high with sources), cost per send computed from the Operator's price table and Unipile, KPI status thresholds, test-split and re-plan settings.
- `examples/`: 9 good, 10 bad (used-car dealers, clinics, real-estate brokers, jewellery, car rental, logistics).
- `testset/`: 20 cases (9 locked), a rubric (9 general and 38 rule-level hard checks, 5 judge criteria) and a pass rule.

**Locked in v1.0:** brief limits; owner switches (never proposable); needs-detail on every channel and touch; verified details only; role addresses only for company contacts; calling only with the full UAE pack; form and tender rules; channel caps from the Operator; one owner per company; company-wide pause on any reply; DNC across every channel; allowed hours; volume ≤ healthy capacity and platform limits; never add accounts to outrun complaints; unverified prices never guessed; one variable per test; health triggers re-plan at once; changes after approval are proposals; UAE call rules; sender accounts only for sending; plan and decision log.

**Conflicts and open points for a human decision** (detail in PLAYBOOK "Conflicts")
1. K1 "Redone after 200 sends" vs statistical precision: v1.0 re-plans at 200 only when the Wilson interval excludes the forecast range.
2. K2 The ±25% KPI needs about 62 meetings per channel; the first campaign will report `insufficient_data` or `inconclusive`.
3. K3 Resolution 56/2024: B2B scope and a single-source claim that it covers social-media marketing messages; legal review before calling and before scaling cold WhatsApp.
4. K4 No credible WhatsApp cold B2B benchmark; WhatsApp priors are the SOP target and labelled starting values.
5. K5 Two channels per person vs people with one detail: flagged, never padded.
6. K6 Human cost in cost per meeting needs an owner-set hourly rate.
7. K7 SOP "every Friday" vs decision #12: follows #12.

**Not verified (kept as labelled defaults):** positive-reply share and reply-to-meeting priors (no published source), WhatsApp and calling ranges, the 50% coverage line, UAE SIM and verification-credit costs, Sales Navigator price, Resolution 56 text.

**Next review trigger:** the first 200-send checkpoint on any channel, the first health event, the first Agent 7 handover rejection, an owner decision on K3 or K6, or the first KPI status other than `insufficient_data`.
