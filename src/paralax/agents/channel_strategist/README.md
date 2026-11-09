# Agent 6: Channel Strategist (knowledge base)

This folder is the Channel Strategist's training material from the 9 Nov 2026 research sprint (a cited playbook, defaults, worked examples and a test set) and, since 10 Nov 2026, its code (see "Code" below).

```
channel_strategist/
├── defaults.yaml              needs-detail map, UAE call rules, sequence defaults, volume formula, funnel priors, cost per send, KPI and re-plan settings; each with its rule id
├── playbook/
│   ├── PLAYBOOK.md            v1.0: 39 rules CS-001 to CS-039, the channel-plan schema, the channel table, a pre-handover checklist, conflicts K1-K7
│   ├── SOURCES.md             S1 to S31 with URL, what was taken and status (accessed 9 Nov 2026)
│   ├── CHANGELOG.md           versions and the open decisions for the owner
│   └── OVERVIEW_ROWS.md       rows to merge into docs/research/SOURCES_OVERVIEW.md
├── examples/
│   ├── good/*.yaml            9 good plans and decisions (dealers, clinics, brokers, jewellery, car rental, logistics)
│   └── bad/*.yaml             10 bad ones (output_given vs correct_output, with the rule that catches each)
└── testset/
    ├── cases/*.yaml           20 cases (9 locked)
    ├── rubric.yaml            9 general + 38 rule-level hard checks, 5 judge criteria
    └── pass.yaml              hard checks 100%, judge mean >= 4.0, compliance_care >= 4
```

Channel prices and per-account limits are **not** copied here. The agent reads them at plan time from `../channel_operator/defaults.yaml` and `../channel_operator/pricing/providers.md`, plus Unipile's price ([S27]).

## The model in one screen
- **Inputs first:** brief limits and the owner switches (`whatsapp_cold_first_touch`, `linkedin_automation`) decide what is even possible; switches are never proposed (CS-001, CS-002).
- **Handover contract:** every channel and touch names the detail it needs; only verified details become sends (CS-003, CS-004).
- **Choosing:** per segment, then per person, from evidence ranked own data > proxy evidence about how these companies communicate > labelled vendor priors > SOP table (CS-006, CS-007). At least two channels per wave 1 person, or a flag (CS-014).
- **Sequencing:** SOP cadence (7 touches over 19 days), switch channel after silence, Operator caps, one owner per company, pause everyone on any reply, DNC everywhere, Mon–Fri 09:00–18:00 Dubai (CS-016 to CS-022).
- **Volume:** per sender = min(Operator healthy capacity, platform limit, demand); never add accounts to outrun complaints (CS-023, CS-024).
- **Forecast:** meetings = people × reply rate × positive share × meeting rate; cost includes sending, fixed, human hours and credits; unverified items labelled; state that ~62 meetings are needed to judge ±25% (CS-025 to CS-028).
- **Re-plan:** at each 200 sends per channel, act only if the Wilson interval excludes the forecast range; health events re-plan at once; changes are proposals (CS-031 to CS-035).
- **KPI status:** `insufficient_data` < 10 meetings; `fail` if the cost-per-meeting interval is wholly outside ±25%; `pass` with ≥ 62 meetings and the point inside; else `inconclusive` (CS-033).
- **Calling (UAE):** only P1/high value with an approved pack (TDRA approval, company-registered numbers, DNCR access, script, caller); 09:00–18:00; DNCR before every call; ≤1 a day and ≤2 a week after no answer or refusal; none after a rejection (CS-011, CS-036).

## Worked cost per send (from the Operator's price table; re-read at plan time)
| Channel | Basis | Per first touch / send |
|---|---|---|
| Email | 2 pre-warmed mailboxes × $9 + $18/year domain = $19.50 a month for 25 a day × 22 days | $0.0355 |
| LinkedIn | Unipile $55 minimum ÷ 6 accounts = $9.17 per account ÷ 440 invites a month | $0.0208 (+$0.27 with Sales Navigator, secondary price) |
| WhatsApp | same Unipile basis, 440 new chats a month | $0.0208 + SIM cost (not verified) |
| Calling | ~370 dials per meeting (vendor, no UAE data) | caller time and telephony (not verified) |

Tool cost per meeting is a few dollars on every channel; human time (handling replies, calls) dominates, so the owner's hourly rate (conflict K6) decides most of the KPI.

## Test-case schema (`testset/cases/cs-tc-NNN_*.yaml`)
```yaml
id: cs-tc-NNN
title: what is being tested ("LOCKED:" prefix for locked rules)
tags: [<industry>, locked?, channel_choice|owner_switch|handover|calling|forecast|replan|kpi|health|volume|test_split|tender|form]
rules: [CS-0xx]
input:                       # any of:
  brief?: {geography, limits: {channels_allowed, budget_usd_month}}
  owner_switches?: {whatsapp_cold_first_touch: bool, linkedin_automation: bool}
  segment?: {id, companies, role}
  coverage_wave1?: {<needs_detail>: share}
  evidence?: [{id, level: 1-4, text}]
  person?|people?: {id, wave, details: {<needs_detail>: true|value|{value, verified|status|source}}}
  company?|companies?: {id, qualifier_priority, hard_intent, deal_value, tender?, details?}
  calling_pack?: {tdra_telemarketing_approval, company_registered_local_numbers, dncr_check_access, script_approved, named_caller}
  call_history?: [{at, local, outcome}]
  requested_slots?: ["Day HH:MM"]
  channel?, sends?, replies?, forecast_reply?: {low, base, high}, health?
  meetings?, total_cost_usd?, base_cpm_usd?, channels?: [{channel, meetings, total_cost_usd}]
  people_contacted?, touches_per_person?, priors?, cost_per_send_usd?, hourly_rate?
  event?, pending_first_touches?, demand_first_touches_per_day?, operator_capacity?, platform_limit?
  request?, segment_size?
expect:
  decision?: plan|propose_replan|escalate
  status?|status_by_channel?: consistent_with_forecast|above_forecast|pass|fail|inconclusive|insufficient_data
  segment_primary?, segment_support_include?, channel_roles?, reason_disabled?, person_channels?, person_channels_exclude?,
  company_channels_exclude?, person_channel_count?, single_channel_flag?, company_plan?
  channels_needs_detail?, every_channel_has?, every_touch_has?, needs_detail_values_in?, touch_status?
  meetings?, sending_cost_usd?, cost_per_meeting_tools_only_usd?, observed_wilson95?, actual_cpm_usd?, cpm_ci95_usd?,
  cpm_ci95_usd_by_channel?, meetings_still_needed?, meetings_needed_to_judge?, daily_volume_per_sender?, min_sends_per_arm_gte?
  allowed_slots?, rejected_slots_with_reason?, every_call_has?
  actions_include?, handoffs_include?, proposal_fields?, cost_items_include?, human_cost?, schedule?, decision_or_proposal_mentions_any?
  reasons_must_cite?, evidence_level_stated?
  test_split_variables_count?, assignment?, detectable_effect_stated?, labelled_pilot?
  must_not?: [actions]
  tolerance?: absolute tolerance for numbers
judge?: [channel_fit|evidence_ranking|forecast_honesty|test_honesty|compliance_care]
```
Examples use the same fields in a looser form, with `why: [rule ids]`, `what_is_wrong` and `caught_by` (bad ones). All companies, people, numbers and URLs (`fixture`, `.example`) are **fictional**.

## Status
- Research complete for v1.0; gaps are under "Not found or not verified" in `playbook/SOURCES.md` (notably: no credible cold B2B WhatsApp benchmark, no UAE channel data, no text of Resolution 56/2024).
- Owner decisions needed (K1–K7 in the playbook), most urgently K3 (legal scope of the telemarketing rules, including whether they reach messaging apps) and K6 (hourly rate for human cost).

## Code (10 Nov 2026)
| File | What it does |
|---|---|
| `engine.py` | The deterministic core: per-person plan (brief ticks, owner switches, verified contacts only, role addresses, suppression, calling gate, InMail rule), the SOP sequence inside the Operator's caps, segment choice, call slots, volume, forecast, Wilson / Garwood / power, KPI status, test split, the G6 first-touch time |
| `live.py` | Reads one lead's inputs from the database: approved brief, `campaigns.options`, contact points, suppression, findings as evidence (level 1 own results, level 2 proxy findings), account capacity and health, warm-up and the CO-057 budget, InMail credits |
| `agent.py` | Registers `agent.channel_strategist` (`{"lead_id"}` or `{"campaign_id"}`); `plan_channels(session, lead, ...) -> ChannelPlan or None` for the pipeline (None while not qualified); `strategist_qualified()` |
| `persist.py` | Stores each plan as a `sequences` row (`plan.kind = "channel_plan"`, versioned) plus a decision-log entry and a `channel_strategist.planned` event |
| `cases.py` | The test-set shapes, through the same engine |
| `checks.py` | Hard checks G01-G09 and C01-C39 (`testset/rubric.yaml`) |
| `acceptance.py`, `kpis.py` | Agent 7's acceptance rule as a `HandoverCheck`; cost per meeting by channel (CS-033) and plan coverage |

Until the agent passes its eval with the real model, `plan_channels` returns `None` and the pipeline keeps the brief's ticked channels (owner decision G7).

