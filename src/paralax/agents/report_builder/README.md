# Agent 5 · Report Builder: knowledge base

The Report Builder turns Agent 4's findings and Agent 2's scores into:
- the **industry view**: median, spread, and what the top performers do differently
- **one page per company**: result, rank against n peers, evidence, what the gap costs in their terms (labelled as an estimate), how the best peers compare, and the data date

That page is "jab 2". Agent 9 accepts it only if every P1/P2 company has a rank and one headline fact in a single sentence (SOP V3, Agent 5). This folder holds the training material; the code is built on day 2.

```
report_builder/
  README.md                 this file: layout and schemas
  defaults.yaml             every default, each citing its rule id
  playbook/
    PLAYBOOK.md             v1.0, 28 rules (RB-001 … RB-028)
    SOURCES.md              S1–S18, with verification status
    CHANGELOG.md            versions and open points with the SOP
  examples/good/*.yaml      9 worked examples (4 industries)
  examples/bad/*.yaml       10 failure examples, each with the fix
  testset/cases/*.yaml      22 graded cases
  testset/rubric.yaml       hard checks (H-RB-*) and judge items (J-RB-*)
  testset/pass.yaml         pass bar: hard 100%, judge mean ≥ 4.0
```

**Industries covered:** `used_car_dealers`, `clinics`, `real_estate_brokers`, `jewellery_accounting`.

## Core computations (deterministic; implement exactly)
- **Comparable set** (RB-003): the same metric, script and version, primary archetype, channel and time band; `comparable: true` and `rankable: true`. n is the size of this set.
- **Direction** (`defaults.yaml › metric_direction`): latency and days are lower-is-better; response rates are higher-is-better.
- **Censored** values (`censored: true`) are worse than every observed value and tie with each other (RB-007).
- **Rank** is competition ranking: rank = 1 + the number of peers strictly better. Ties are shown as "joint".
- **Display** (RB-010):
  - n ≥ 10: `rank r of n (<quartile band>)`, with band index = floor(4·(r−1)/n)
  - 5 ≤ n ≤ 9: `x of the other n−1 <peers> replied faster`
  - n < 5: no rank; block the page and return it to Agent 4
- **Percentile** (RB-011): only for n ≥ 20, = floor(100 · peers strictly worse ÷ (n−1)), worded "faster than X% of peers".
- **Median**: censored values count as +∞. If the middle position is +∞, the median is written "more than <window>".
- **IQR**: 25th and 75th percentiles, by linear interpolation.
- **Threshold shares**: count values ≥ threshold, with censored values included.
- **Top group** (RB-008):
  - n ≥ 30: ceil(10% of n)
  - 10 ≤ n < 30: the top 3
  - otherwise: none
  Compare only observed behaviour flags, as "x of y top vs x of y rest", and keep a behaviour only if the gap is ≥ 20 points.
- **Rounding** (RB-012):
  - under 1 minute: "within a minute"
  - under 180 minutes: whole minutes
  - otherwise: hours with 1 decimal, dropping ".0"
  - percentages and days: integers
  - always name the clock

## Input schema
The findings follow the Proxy Researcher finding schema (`../proxy_researcher/README.md`). The Report Builder also reads:
```yaml
company: {id, name, priority: 1|2|3, scores: {...}}        # Agent 2
person_role: owner_or_gm | sales_or_ops_manager | finance   # Agent 8, for RB-020 framing
offer_allow_list: [{id, value, text}]                       # brief: our own numbers, e.g. "under 2 minutes"
assumptions_allowed: [{id, range: [low, high], unit, basis}] # approved assumptions for estimates
```

## Output schema (one company page)
```yaml
page:
  company_id: str
  version: int
  data_as_of: date
  headline: {text: str, finding_id: str}                     # RB-016, one sentence
  your_result: {text: str, finding_ids: [str]}
  where_you_rank: {mode: ordinal|count|none, rank: int, joint: bool, n: int, band: str,
                   better_count: int, percentile: int|null, text: str}
  evidence: [{type, ref, redacted: [staff_names]}]
  cost_estimate: {mode: estimate|no_gap|omitted, text: str, formula: str,
                  inputs: [{value, origin}], range: [low, high], context_lines: [str]}
  best_peers: {group_rule: str, behaviours: [{behaviour, top: "x of y", rest: "x of y"}], text: str}
  how_we_measured: str
  chart: {type: dot_strip|sorted_bar, title, subtitle, alt_text}
  footer: str
  numbers: [{text: str, origin: finding_id|derived_from|allow_list_id|estimate_id|context_source, ref: str}]   # RB-002
industry_view: {n, n_replied, median_minutes, median_display, iqr_minutes: [p25, p75], fastest_minutes,
                non_replies, shares: {">=60": {count, percent}, ">=480": {count, percent}}, label: str|null}
status: ready | blocked
returned_to: agent_4|null
reason: str|null
```

## Example file schema
The schema is the same as the Proxy Researcher's:
```yaml
id: str
industry: str
rules: [RB-…] | rules_violated: [RB-…]
input: {...}
output: {...}
why_good: [...] | what_is_wrong: [...]
fixed: {...}
```
- Numbers in examples come from the SOP: 115 dealers, a 126-minute median, 58% ≥ 1 hour, 30% ≥ 8 hours, 3 that could not handle Arabic, and Falcons GT's 12.5 hours with 395 cars.
- Numbers in examples also come from test fixtures. Where a value would need real data (e.g. Falcons GT's true rank), the example uses a placeholder `<r>`.

## Test case schema (`testset/cases/*.yaml`)
```yaml
id: rb_tNN_<slug>
industry: str
type: build_page | build_section | rank | industry_view | validate_draft | update
rules: [RB-…]
input:
  target: str                  # company_id
  company_names: {id: name}
  findings: [ {company_id, finding_id, metric, value, censored, kind, comparable, n?, rankable?, ...} ]
  draft_page: {...}            # validate_draft cases only
expected:
  rank_display: {...}          # exact
  industry_view: {...}         # exact numbers
  headline: {one_sentence, max_words, must_include: [...], must_not_include: [...], example: str}
  cost_section: {...}
  verdict: accept | reject     # validate_draft
  failed_rules: [RB-…]
hard_checks: [H-RB-…]
```
Expected values were computed by script from the fixtures. The `example` headlines are reference answers for the judge, not exact-match strings.

## Open points (see CHANGELOG)
- Best peers are shown **anonymously**: Gate 6 forbids naming other campaign companies.
- "126 minutes on average" in `PROJECT_CONTEXT.md` §1 should read **median**, and should be the company's own value.
- Campaigns with fewer than 5 comparable peers cannot produce the SOP-required rank; they need more peers first.
