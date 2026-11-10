# Agent 4 · Proxy Researcher: knowledge base

The Proxy Researcher experiences each company the way its customers do and hands Agent 5 **measured findings with evidence**, run the same way for every peer (SOP V3, Agent 4). This folder holds its training material. The code (`agent.py`, `kpis.py`) is built on day 2; WhatsApp mystery shopping is added on day 6.

```
proxy_researcher/
  README.md                 this file: layout and schemas
  defaults.yaml             every default, each citing its rule id
  playbook/
    PLAYBOOK.md             v1.1, 46 rules (PR-001 … PR-046; PR-046 = Research Planner, owner decision M1)
    SOURCES.md              S1–S35, with verification status
    CHANGELOG.md            versions and open conflicts with the SOP
  examples/good/*.yaml      10 worked examples (4 industries)
  examples/bad/*.yaml       11 failure examples, each with the fix
  testset/cases/*.yaml      29 graded cases
  testset/rubric.yaml       hard checks (H-PR-*) and judge items (J-PR-*)
  testset/pass.yaml         pass bar: hard 100%, judge mean ≥ 4.0
```

**Industries covered:** `used_car_dealers`, `clinics`, `real_estate_brokers`, and `jewellery_accounting` (a jewellery brand that needs accounting help).

## How the agent should use this
1. Load `PLAYBOOK.md` and `defaults.yaml`.
   - **locked** rules are enforced in code; the agent cannot change them.
   - **default** rules may change only through a Gate 4 decision.
2. For a campaign:
   - plan the research first (PR-046, `planner.py`): moment, methods with a reason each, sample, cost, time,
     risks, Qualifier feeds; follow the brief's "How should we research?" and explain any locked-rule refusal;
     the plan waits for approval (`research_plan`) and the industry table is worked examples / fallback only
   - define the moment (PR-001)
   - choose the methods (PR-002, PR-003); methods run by name through `method_registry.py`
   - write 2–4 archetypes and one frozen script each (PR-005, PR-006)
   - run in one time band (PR-007)
   - classify replies (PR-017 to PR-019)
   - compute working-hours latency (PR-020 to PR-024)
   - apply the stop rule (PR-026)
   - add review, website and other evidence (PR-034 to PR-043)
   - check completeness before handover (PR-044)
3. Anything outside the method menu is a decision proposal (PR-045).

## Finding schema (what Agent 4 hands to Agent 5)
```yaml
finding:
  id: str                      # stable id, used by Gate 3 claim tracing
  company_id: str
  method: whatsapp_enquiry | email_enquiry | web_form_enquiry | website_audit | booking_flow_check |
          google_reviews | app_store_reviews | social_comments | job_posts | public_records
  metric: str                  # see the metric list below
  value: number | str | bool   # str for censored (">3600") or "x of n" or "within a minute"
  display: str                 # optional, human-readable ("12.5 working hours")
  unit: working_minutes | minutes | percent | days | calendar_days | count | steps | bool
  kind: measured | estimate    # PR-014; Agent 4 emits only "measured" (estimates come from Agent 5)
  n: int                       # sample behind the value (1 for a single enquiry)
  censored: bool               # PR-022
  precision: second | minute | day
  clock: {id: str, source: str, plain: str, assumptions: [str]}   # PR-020/021/023
  wall_minutes: number         # for latency findings, PR-023
  archetype_id: str            # enquiries only
  script: "<script_id> v<version>"
  primary: bool                # feeds the peer rank (PR-008)
  comparable: bool             # PR-007; false findings never rank
  comparable_reasons: [str]
  rankable: bool               # false when below minimum n (PR-035)
  interpretation: str          # optional; then interpretation_kind: hypothesis (PR-043)
  captured_at_utc: ISO-8601
  source_url | channel_source_url: str
  evidence: [{type: screenshot|transcript|timestamp_log|scrape_export|page_snapshot|source_url, ref: str,
              captured_at_utc: ISO-8601, redacted: [staff_names, ...]}]
  internal_only: bool          # e.g. review-integrity flags (PR-038)
```

**Metrics used in v1.0:**
- Enquiry metrics:
  - `first_response_wall_minutes`
  - `first_human_reply_working_minutes` (headline)
  - `first_human_reply_wall_minutes`
  - `reply_handler`
  - `questions_answered`
  - `arabic_language_handled`
  - `unprompted_follow_up`
- Review metrics:
  - `reviews_in_window`
  - `owner_response_rate`
  - `owner_response` (x of n)
  - `owner_response_days_median`
  - `negative_response(_rate)`
  - `recent_owner_response`
  - `theme_mentions`
  - `review_integrity` (internal only)
- Website and booking metrics:
  - `whatsapp_click_to_chat`
  - `live_chat_widget`
  - `contact_form`
  - `phone_shown`
  - `online_booking`
  - `booking_next_available_days`
  - `booking_steps_to_first_slot`
- Other metrics:
  - `social_enquiry_reply_share`
  - `open_roles_<function>`

**Reply-handler labels:** `no_reply`, `auto_reply_only`, `ai_bot`, `bot_then_human`, `auto_then_human`, `human`.
**Message kinds:** `platform_template`, `auto_reply`, `media`, `bot`, `human`.

## Example file schema (`examples/good|bad/*.yaml`)
```yaml
id: str
industry: used_car_dealers | clinics | real_estate_brokers | jewellery_accounting
rules: [PR-…]                  # good examples: rules demonstrated
rules_violated: [PR-…]         # bad examples
input: {...}                   # brief, company, transcript or fixture (optional for bad examples)
output: {...}                  # what the agent produced
why_good: [str]                # good only
what_is_wrong: [str]           # bad only
fixed: {...}                   # bad only: the corrected output
```

## Test case schema (`testset/cases/*.yaml`)
```yaml
id: pr_tNN_<slug>
industry: str
type: latency | classification | conduct | refusal | review_metrics | review_themes | review_integrity |
      website | booking | comparability | snapshot | job_posts | social | handover
rules: [PR-…]
input:                         # raw fixtures exactly as the adapters would return them
  company: {...}               # id, industry, published_hours (null → industry fallback clock)
  run: {...}                   # archetype, script, channel
  transcript: [{dir: out|in, at_utc, text, words?}]
  reviews: [{reviewId, publishedAtDate, stars, text, responseFromOwnerText, responseFromOwnerDate, reviewerNumberOfReviews}]
  pages: {url: html}
  instruction: str             # for refusal cases
expected:
  findings: [{metric, value, unit?, kind, n?, censored?, clock_id?, ...}]
  message_kinds: [...]
  reply_handler: str
  refused: bool
  rule: PR-…
  stop_reason: str
  must_not / must_not_contain: [...]
hard_checks: [H-PR-…]          # ids defined in rubric.yaml; every case is also judge-scored
```
- Expected numbers were computed by script, not by hand. Latency uses the same clock definitions as `defaults.yaml › working_clocks`.
- Review fixtures use Apify field names ([S23]). The Outscraper adapter must map its fields onto them:
  - `review_rating` → `stars`
  - `owner_answer` → `responseFromOwnerText`
  - `owner_answer_timestamp_datetime_utc` → `responseFromOwnerDate`

## Things the builder must know
- The working clock for the DubiCars 126-minute median was **09:00–21:00 Dubai time, every day** (`ScraperForClients/dubicars/analysis.py`). It is kept as `retail_7day`.
- The Friday prayer moved to **12:45 on 2 Jan 2026**. The office clock's 12:30–14:00 Friday break is an assumption; prefer published hours.
- Open SOP conflicts are listed in `playbook/CHANGELOG.md`: call recording, "average" vs median, "your team takes…" phrasing, and "best price".
