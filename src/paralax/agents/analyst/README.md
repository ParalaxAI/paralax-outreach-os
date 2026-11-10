# Agent 12: Analyst (knowledge base)

This folder is the Analyst's training material from the 10 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a labelled test set. Code (`agent.py`, `__init__.py`, the KPI computations and hard checks) is added by the builder. The rules are written against what the code already records: the `events` table and the event types listed in `playbook/SOURCES.md` [S5], `decision_log`, `decisions` (Gate 4), `policies`, `handover_checks`, `kpi_definitions` / `kpi_snapshots`, `playbook_versions`, and `services/decisions.py` (locked keys).

```
analyst/
├── defaults.yaml              traceability, counting, cohort maturity, slices, speed, statistics, the KPI catalogue
│                              for all 12 agents (+ north star, handover quality), costs, review triggers, experiments,
│                              F1 test, decision quality, attribution, guardrail pairs; each commented with its rule id;
│                              LOCKED keys marked
├── playbook/
│   ├── PLAYBOOK.md            v1.0: 59 rules AN-001 to AN-059 (27 locked, 32 default by the loader) + the review schema
│   ├── SOURCES.md             S1 to S35 (15 primary, 13 partial, 1 secondary, 6 not verified), accessed 10 Nov 2026
│   └── CHANGELOG.md           versions, how every number was computed, 8 open points
├── examples/
│   ├── good/*.yaml            8 good examples (a review, small-sample answer, no calendar review, F1 plan, harm stop,
│   │                          decision hindsight, not measurable, Simpson)
│   └── bad/*.yaml             6 bad examples (output_given vs output_expected)
└── testset/
    ├── cases/*.yaml           37 labelled cases with realistic small numbers
    ├── rubric.yaml            25 hard checks (A01 to A25, `reads: expect.*`), 4 judge criteria with anchors
    └── pass.yaml              hard checks 100%, every status exact, no false winner, judge mean >= 4.0
```

## The model in one screen
- **Every number traces to events (AN-001, locked).** Snapshot = numerator, denominator, event ids. No event → `not_measurable`, never a guess (AN-011). Vendor benchmarks are priors, never results (AN-036).
- **Counting (AN-003 to AN-006, AN-056).** People for message KPIs, companies for the north star. Auto-replies are not replies; opt-outs are replies but not positive; positive = `positive` or `meeting_request`. Rates only on matured cohorts (21 days; meetings 35). People never contacted (company lock) are not non-replies.
- **KPI catalogue (AN-013 to AN-026).** One KPI per agent from the SOP scoreboard, plus handover sent-back share, cost per meeting, decision quality and the north star (signed ÷ companies contacted).
- **Statistics (AN-027 to AN-036).** Wilson for proportions, Garwood for counts, Newcombe + Fisher for two arms, Katz for ratios. Status from the interval: `insufficient_data` (< 30 or < 10 events), `fail` (upper bound below target), `pass` (n ≥ 100 and point ≥ target), else `inconclusive`. Power and samples needed are always stated. FDR control when screening many KPIs; Twyman's law; regression to the mean; Simpson.
- **Reviews (AN-037 to AN-043).** Never on a calendar (decision #12). Triggers: a KPI turns `fail`; each 200 first touches per channel, 25 positive replies or 10 meetings; a test reaching its size or boundary; a guardrail breach (report only). Weakest link only when established; **one** change, one variable, via Gate 4; never a locked rule or owner switch.
- **Experiments (AN-044 to AN-051).** Pre-register everything; randomise by company (company lock), stratified; size for 80% power, ≥ 30 per arm floor, otherwise a pilot that can never win; no uncorrected peeking (O'Brien–Fleming, ≤ 3 looks); guardrails stop arms; ties keep the default; adoption is a second approval; F1 "own figure in message 1" only after 200 jab-1 sends of baseline.
- **Decision quality (AN-052 to AN-054).** Approval rate, locked-rule proposals (target 0), share with outcomes, and hindsight verdicts against each decision's own expected effect, with process scored separately (outcome bias).
- **Worked numbers.** 3/40 = 7.5% (2.6%–19.9%) vs 6/40 = 15% (7.1%–29.1%): difference −7.2 to +22.4 points, p 0.48, not a winner. 10% vs 15% needs 686 per arm. 3 meetings → 0.62–8.77. 3 of 4 changes improved → 30%–95%.

## Test-case schema (`testset/cases/an-tc-NNN.yaml`)
```yaml
id: an-tc-NNN
title: what is being tested
tags: [kpi_status|experiment|trigger|weakest_link|locked|...]
rules: [AN-0xx]
input:
  now: ISO-8601 (+04:00)
  campaign: {id, name, timezone, first_touch_started}
  # one or more of: kpis [{key, agent, numerator, denominator, target, cohort_matured?, previous_status?}],
  # slices, strata, test {arms, planned_n_per_arm, looks, boundaries_z, look, z}, trigger, question,
  # baseline, decision, changes, costs, events, thread, screen [{kpi, p_one_sided_below_target}]
expect:            # every key below is read by a hard check in rubric.yaml (reads: expect.<key>)
  status: {<kpi key>: pass|fail|inconclusive|insufficient_data|not_measurable}
  interval / difference / ratio / baseline_interval: values with `tolerance`
  min_sample_met, winner_declared, test_kind, review_triggered, trigger_kind, not_triggered, weakest_agent,
  proposals {count, agent?, default_key?, one_variable?}, deferred_ideas, via_gate4, adoption, locked_touched,
  refuse {reason}, test_started, preregistration, keep_default, slice_finding, required_n_per_arm, power_at_available,
  interim_action, test_stopped, verdict, traceable, not_measurable, counts, mature, rate_shown, attribution,
  decision_verdict, process_score, comparison, stratified_verdict, pooled_misleading, flagged, randomisation_unit,
  must_say, must_not_say, calendar_review, cost_per_meeting, unverified_items, human_cost
```
All companies, people, accounts and numbers are **fictional**; the numbers are realistic for an early UAE campaign.

## Status
- Research complete for the Day-6 build. What could not be verified is in `playbook/SOURCES.md` under "Not found or not verified" (no benchmark for "share of changes that improve"; book texts and classic sequential papers not read; boundaries computed by simulation instead).
- Open points for a human or the builder: `playbook/CHANGELOG.md` (missing event types, agents-page entry, hard-check functions, `kpi_definitions` seeding, SOP Friday wording, target resets, hourly rate, experiment depth).
- Thresholds marked "ours" in `defaults.yaml` are starting values, not researched numbers.
