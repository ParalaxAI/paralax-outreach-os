# Analyst playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a trigger (a KPI miss, a wrong status found live, a false winner, a missed trigger), never on a date.

## v1.0 · 10 Nov 2026 · research sprint

**Trigger.** Build plans ([S4]): the Analyst (Agent 12) is built on Day 6 and needs a cited knowledge base first (experiment design, small-sample statistics, sequential testing; KPI cards for all 12 agents traceable to events; result-triggered reviews; decision-quality KPIs).

**Added**
- `PLAYBOOK.md`: 59 rules, AN-001 to AN-059, in eight sections (measurement and traceability; the KPI of each agent; small-sample statistics; result-triggered reviews; experiments; decision quality; attribution and caveats; hard limits) + the review output schema. The loader counts 27 as locked and 32 as default by their first word; several rules are mixed (a locked principle with default numbers), which the rule text says.
- `SOURCES.md`: S1–S35 (15 primary, 13 partial, 1 secondary, 6 not verified).
- `defaults.yaml`: traceability, counting, cohort maturity, slices, speed, statistics, the 19-entry KPI catalogue for all 12 agents plus the north star and handover quality (formula, events, unit, target, method), cost, review triggers, experiments, the F1 test, decision quality, attribution, guardrail pairs, target resets; LOCKED keys marked.
- `examples/`: 8 good, 6 bad.
- `testset/`: 37 cases (an-tc-001 to an-tc-037) with realistic small numbers and intervals computed by script; `rubric.yaml` (25 hard checks A01–A25 reading `expect.*` paths, 4 judge criteria), `pass.yaml` (hard checks 100%, every status exact, no false winner, judge mean ≥ 4.0).

**How the numbers in [S7] and the test set were computed** (scipy 1.18.1, so a reviewer can rerun them):
- Wilson: centre (p + z²/2n)/(1 + z²/n), half-width z·√(p(1−p)/n + z²/4n²)/(1 + z²/n), z = 1.959964.
- Garwood: lower χ²(0.025; 2k)/2, upper χ²(0.975; 2k + 2)/2.
- Newcombe hybrid score: d − √((p₂ − l₂)² + (u₁ − p₁)²) to d + √((u₂ − p₂)² + (p₁ − l₁)²) with the Wilson limits of each arm.
- Sample size per arm: (z₀.₉₇₅·√(2p̄(1−p̄)) + z₀.₈·√(p₁(1−p₁) + p₂(1−p₂)))² / (p₁ − p₂)².
- Peeking and O'Brien–Fleming: Monte Carlo on cumulative standard normal sums at equally spaced looks (200,000 and 400,000 runs; seed 1); OBF constant found by bisection on the overall rejection rate.
- Exaggeration ratio and sign error: Gelman & Carlin's `retrodesign` logic, 2,000,000 draws.
- Katz: exp(ln RR ± z·√(1/a − 1/n₁ + 1/b − 1/n₂)). Fisher exact: `scipy.stats.fisher_exact`, two-sided.

**Locked rules match the existing guardrails and owner decisions**: traceable numbers only (AN-001, AN-011; SOP acceptance rule); results, not the calendar (AN-037, AN-038; decision #12, which overrides the SOP's "every Friday"); one variable at a time (AN-040; guardrail 5); every change through Gate 4 and a second approval to adopt (AN-041, AN-050; §3a); no locked rule, guardrail or owner switch ever proposed or tested (AN-042; owner decisions B, C; `services/decisions.py`); no winner from small, unregistered, peeked or pilot tests (AN-030, AN-031, AN-044, AN-046, AN-047, AN-049); harm stops tests (AN-048; owner decisions C); F1 keeps CW-012 until the owner approves (AN-051).

### Open points for a human or the builder (not decided here)
1. **Missing event types** (`orchestrator`, `services/booking.py`): `meeting.attended` / `meeting.no_show`, `proposal.sent`, `deal.won` / `deal.lost` as events (today only lead states), and a seed-test inbox-placement result. Until they exist, Conversation Manager attendance, Channel Operator placement and parts of the funnel are `not_measurable` (AN-011).
2. **Agents page catalogue.** `services/agent_catalog.py` has no `DISPLAY_NAMES` / `ORDER` entry for `analyst`. As with the Conversation Manager (its open point 9), `tests/web/test_research_pages.py::test_agents_page_lists_agents_with_source_counts` may fail now that this folder exists. One line each; outside this folder.
3. **Hard-check functions.** `testset/rubric.yaml` names A01–A25; no function is registered for them yet (`training/hard_checks.py` fails unknown checks by design). The builder registers them with `@register_check(..., agent="analyst")`.
4. **`kpi_definitions` seeding.** The catalogue in `defaults.yaml` `kpis:` should be loaded into `kpi_definitions` (key, agent, target, direction, unit). Keys use `__` instead of `.` because the defaults loader reads plain YAML keys.
5. **The SOP's Friday review** is replaced by result triggers (decision #12). The SOP text itself is unchanged; whoever edits the SOP next may want to align it.
6. **Starting targets** (SOP "reset after week 4") are reset only from data through a proposal (AN-059). The owner may prefer to keep some targets fixed as ambitions; that is an owner decision.
7. **Hourly rate** for human cost is unset (Channel Strategist open point K6); cost per meeting shows hours until it is.
8. **Experiment framework depth** (always-valid inference, CUPED-style variance reduction, Bayesian reporting) is deferred to after week 1 per the build plan; v1.0 uses fixed-sample tests with optional O'Brien–Fleming looks.
