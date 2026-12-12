# Sending limits as campaign and account settings: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every sending limit (warm-ups, daily volumes, LinkedIn invite and read caps, WhatsApp per-person,
days and hours, gaps) is an owner-set value, edited in the campaign builder, with a recommended value shown per
field. Account-protecting values are stored once per account; the rest per campaign.

**Architecture:** One resolver module, `services/campaign_limits.py`, is the only place limits are read. It
overlays `SendingAccount.config["limits"]` and `Campaign.options["limits"]` on defaults equal to today's values.
The gates get the resolved limits on `SendContext`; planner-side functions take them as a parameter. No DB
migration: both stores are existing JSON columns.

**Tech Stack:** Python 3.13+, SQLAlchemy 2, FastAPI + Jinja, pytest. Run with `uv run --no-sync`.

**Spec:** `docs/superpowers/specs/2026-12-12-campaign-limits-design.md`

## Global Constraints

- Unset = today's behaviour, exactly. Every existing test must pass unchanged except the pins Task 9 converts.
- No ceiling in code on any number. Above the danger lines in `warnings()` the page warns and still saves.
- Legal floor: every send inside 08:00-21:00 Dubai, whatever is set (`check_*` refuses values outside it).
  First-message hours outside 09:00-18:00 = warning. STOP is honoured at any hour.
- Counts are shared: per-day, per-week, pending, per-person and per-company counts are over everything on the
  account / to the person / at the company, across campaigns. The sending campaign's numbers decide.
- Throttled or resting account (`health["state"] == "throttled"` or `rested_until > now`): its daily limit is
  `min(configured, current_daily_volume)`.
- Still locked, untouched: DNC/STOP, pause on any platform warning, evidence-only, automated disclosure,
  `PARALAX_NEVER_SEND_FROM`, GO LIVE by admin only, the go-live hold, the outbox's never-resend rule, the
  WhatsApp 24 h wait after (re)connect, the WhatsApp timelock, LinkedIn's own `platform_limit` figures.
- Agents may not propose `campaign.*` or `account.limits*` keys. Only admins edit limits; members read.
- Do NOT edit any agent knowledge-base file (`playbook/`, `defaults.yaml`, `testset/`): that would force
  re-evaluation.
- Shell heredocs corrupt `\b`/`\n`: write source with Edit/Write. Line length 110.

## Review Focus

1. Two campaigns on Harman's account with different campaign per-day values: each is admitted against its own
   per-day, but the account's invites a week (one value) is the shared total. -> Task 4 test
   `test_two_campaigns_share_the_account_week`.
2. An admin types 23:00 as an end hour, or end before start: refused with a message, nothing saved. -> Task 1
   `test_hours_outside_legal_floor_are_refused`, Task 8 web test.
3. An empty field means "use the default", `0` means "send none": the form must not turn empty into 0. ->
   Task 1 `test_empty_means_default_zero_means_none`.
4. A throttled account with a campaign/account value of 50: still held to `current_daily_volume`. -> Task 2
   `test_a_throttled_account_keeps_the_lower_number`.
5. The running DubiCars send-only campaign (stored `options["send_only"]`, no `limits`): unchanged per-day,
   days, hours, gaps. -> Task 6 `test_existing_send_only_settings_still_apply`.

---

### Task 1: The resolver, defaults and recommendations

**Files:**
- Create: `src/paralax/services/campaign_limits.py`
- Test: `tests/unit/test_campaign_limits.py`

**Interfaces:**
- Produces:
  - `Mode = Literal["warmup", "full"]`
  - `@dataclass(frozen=True) class Hours: days: frozenset[int]; first: tuple[time, time]; friday_end: time | None; reply: tuple[time, time]; holidays: frozenset[tuple[int, int]]`
  - `@dataclass(frozen=True) class AccountLimits: mode: Mode; daily_actions: int; invites_per_day: int; invites_per_week: int; pending_max: int; profile_reads_per_day: int; reads_per_company_per_day: int; whatsapp_new_chats_per_day: int | None; email_per_inbox_per_day: int; min_gap_seconds: float; throttled: bool`
  - `@dataclass(frozen=True) class CampaignLimits: hours: Mapping[str, Hours]; gaps: Mapping[str, tuple[float, float]]; whatsapp_per_person_day: int; whatsapp_per_person_week: int; whatsapp_max_unanswered: int; linkedin_max_unanswered: int; read_days: frozenset[int]; read_hours: tuple[time, time]; read_gap_seconds: tuple[float, float]`
  - `account_limits(account: SendingAccount, now: datetime) -> AccountLimits`
  - `campaign_limits(campaign: Campaign | None) -> CampaignLimits`
  - `check_account_values(channel: str, values: Mapping[str, Any]) -> dict[str, str]` (field -> error)
  - `check_campaign_values(values: Mapping[str, Any]) -> dict[str, str]`
  - `warnings_for(channel: str, acc: AccountLimits | None, camp: CampaignLimits | None, *, account_age_days: int | None) -> list[str]`
  - `RECOMMENDED: Mapping[tuple[str, Mode], Mapping[str, Any]]` keyed by `(channel, mode)`, values = the
    spec's recommendations table (single numbers; ranges as `(min, max)` tuples).
  - `ACCOUNT_KEY = "limits"` (in `SendingAccount.config`), `CAMPAIGN_KEY = "limits"` (in `Campaign.options`)
  - `LEGAL_EARLIEST = time(8, 0)`, `LEGAL_LATEST = time(21, 0)`

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_campaign_limits.py`:
  - `test_unset_equals_today`: a bare LinkedIn account (volume 60, `WARMUP_KEY` today) and a campaign with no
    `limits` -> `mode == "warmup"`, `invites_per_day == 25`, `invites_per_week == 80`, `pending_max == 150`,
    `profile_reads_per_day == 50`, `reads_per_company_per_day == 3`, `daily_actions == 60`; campaign hours for
    whatsapp and linkedin `days == {0,1,2,3,4}`, `first == (09:00, 18:00)`, `friday_end == 11:30`,
    `reply == (09:00, 21:00)`; email `days == {0..6}`; `whatsapp_per_person_day == 1`, `_week == 2`;
    gaps linkedin invites `(180, 600)`, whatsapp `(180, 720)`; `read_gap_seconds == (30, 90)`.
  - `test_mode_default`: LinkedIn: no `WARMUP_KEY`, or `WARMUP_KEY` >= 21 days ago, or
    `health["linkedin_warmup_waived"]` set -> `"full"`, else `"warmup"`. WhatsApp: `"warmup"` while
    `orchestrator/warmup.py` would still ramp the number, else `"full"`. Email: `"warmup"` before the inbox's
    `cold_sends_from`, else `"full"`. `config["limits"]["mode"]` overrides all of these.
  - `test_empty_means_default_zero_means_none`: `config["limits"] = {"invites_per_day": None}` -> 25;
    `{"invites_per_day": 0}` -> 0.
  - `test_hours_outside_legal_floor_are_refused`: `check_campaign_values({"hours": {"whatsapp": {"first":
    ["07:30", "18:00"]}}})` and an end of `"21:30"` and end before start each return an error for that field;
    `["08:00", "21:00"]` returns none.
  - `test_no_ceiling_only_warnings`: `check_account_values("linkedin", {"invites_per_week": 500})` -> no
    error; `warnings_for` returns a line containing "100" for it.
  - `test_a_throttled_account_is_flagged`: `health["state"] = "throttled"` -> `throttled is True`.
  - `test_recommended_covers_every_field`: every `AccountLimits` numeric field for linkedin has a
    `RECOMMENDED[("linkedin", m)]` entry for both modes.

- [ ] **Step 2: Run** `uv run --no-sync pytest tests/unit/test_campaign_limits.py -q`. Expected: FAIL (module missing).

- [ ] **Step 3: Implement** `services/campaign_limits.py`. Defaults are read from where they live today
  (`compliance/uae.UAE_RULES`, `linkedin_budget` constants, `send_planner.PACING`, `email_inboxes`,
  `account.current_daily_volume`) so the numbers have one source. `whatsapp_new_chats_per_day` default `None`
  = "the warm-up decides". `daily_actions` default = `current_daily_volume`. Day lists stored as weekday ints,
  hours as `"HH:MM"` strings.

- [ ] **Step 4: Run** the same command. Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Sending limits: one resolver with today's defaults and recommendations"`

---

### Task 2: LinkedIn account budget reads the resolver

**Files:**
- Modify: `src/paralax/orchestrator/linkedin_budget.py`, `src/paralax/orchestrator/send_only.py` (`_reads_room`, `_send_room`)
- Test: `tests/guardrails/test_linkedin_read_rules.py`, `tests/guardrails/test_linkedin_budget.py`

**Interfaces:**
- Consumes: `account_limits`, `campaign_limits` (Task 1).
- Produces: `daily_cap(account, now) -> int` (unchanged signature; uses `account_limits`: warm-up ramp only when
  `mode == "warmup"`; `min(daily_actions, current_daily_volume)` when `throttled`);
  `invites_left(session, account, now) -> int` (caps from `account_limits`, plus `platform_limit` as today);
  `reserve_profile_read(...)` uses `profile_reads_per_day`, `reads_per_company_per_day`, and the campaign's
  `read_days`/`read_hours`/`read_gap_seconds`.
  `_company_reads_today(session, lead, now)` counts by `CampaignCompany.company_id` across campaigns.
  `in_warmup(account, now)` = `account_limits(...).mode == "warmup"` and inside 21 days.

- [ ] **Step 1: Write the failing tests:**
  - `test_full_mode_has_no_ramp`: `config["limits"] = {"mode": "full", "daily_actions": 50}`, `WARMUP_KEY`
    today -> `daily_cap == 50`.
  - `test_a_throttled_account_keeps_the_lower_number`: same plus `health["state"] = "throttled"`,
    `current_daily_volume = 12` -> `daily_cap == 12`.
  - `test_invite_caps_come_from_the_account`: `{"invites_per_week": 100}` with 85 sent this week ->
    `invites_left > 0`; with the default 80 -> `0`.
  - `test_company_reads_count_across_campaigns`: 3 reads at the same company through another campaign ->
    `company_daily_read_cap`.
  - `test_campaign_read_hours`: campaign `read_days` all week -> a Saturday 12:00 Dubai read is allowed.
  - The 688857d waiver test keeps passing (waived -> mode full).

- [ ] **Step 2: Run** `uv run --no-sync pytest tests/guardrails/test_linkedin_read_rules.py tests/guardrails/test_linkedin_budget.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Replace every read of `PROFILE_READ_DAILY_CAP`, `READS_PER_COMPANY_PER_DAY`,
  `READ_DAYS`, `READ_HOURS`, `READ_GAP_SECONDS` and the UAE-pack invite numbers with the resolver; keep the
  constants as the defaults the resolver reads. `_reads_room`/`_send_room` use the same functions.
- [ ] **Step 4: Run** the step-2 command plus `uv run --no-sync pytest -m guardrail tests/guardrails -q`. Expected: PASS.
- [ ] **Step 5: Commit** `"LinkedIn budget: caps and warm-up from the account's limits"`

---

### Task 3: The send gates read the resolver

**Files:**
- Modify: `src/paralax/orchestrator/gates/base.py` (`SendContext`), `gates/runner.py` (`build_context`),
  `gates/health.py`, `src/paralax/compliance/uae.py`
- Test: `tests/guardrails/test_send_gates.py`, `tests/unit/test_compliance_uae.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `SendContext.account_limits: AccountLimits | None = None`, `SendContext.campaign_limits:
  CampaignLimits | None = None`, filled in `build_context`. `UAEPack` methods take them from `ctx`, falling back
  to `campaign_limits(None)` when absent (so callers outside the runner keep today's behaviour).

- [ ] **Step 1: Write the failing tests:**
  - `test_campaign_hours_allow_a_saturday_whatsapp_first_message`: campaign hours whatsapp days all week ->
    Saturday 10:00 Dubai passes `compliance`; unset -> blocked as today.
  - `test_legal_floor_holds_even_if_stored_values_are_wrong`: `options["limits"]` hand-written with
    `"first": ["06:00", "23:00"]` -> 22:00 Dubai is still blocked.
  - `test_whatsapp_per_person_from_campaign`: `per_person_day = 2` -> a second message the same day passes;
    the third is blocked; counts include another campaign's message to the same number.
  - `test_linkedin_unanswered_from_campaign`: `linkedin_max_unanswered = 2`.
  - `test_health_gate_uses_account_daily_actions`: account `daily_actions = 40`, volume 10, mode full ->
    the 11th send passes.
  - `test_email_inbox_warmup_off`: account `{"mode": "full"}` on an email inbox before `cold_sends_from` ->
    passes; default -> `health:email_warming_up_until`.
  - `test_locked_rules_hold_with_every_limit_off`: all limits maxed / modes full -> a DNC'd person, a STOP'd
    person, and a `PARALAX_NEVER_SEND_FROM` number are still blocked.
- [ ] **Step 2: Run** `uv run --no-sync pytest tests/guardrails/test_send_gates.py tests/unit/test_compliance_uae.py -q`. Expected: new tests FAIL.
- [ ] **Step 3: Implement.** `uae.py`: `allowed_now`, `_invite_limits`, `_recipient_cap`, the two
  unanswered checks and `_send_only_hours` read `ctx` limits; clamp every hour to `LEGAL_EARLIEST..LEGAL_LATEST`.
  The existing `whatsapp.max_unanswered` Policy still works; a campaign value wins when set. `health.py`: daily
  volume, email warm-up and WhatsApp warm-up read `ctx.account_limits`.
- [ ] **Step 4: Run** step 2's command and the guardrail suite. Expected: PASS.
- [ ] **Step 5: Commit** `"Send gates: limits from the campaign and the account, inside the legal floor"`

---

### Task 4: Planner, pools and pacing

**Files:**
- Modify: `src/paralax/orchestrator/send_planner.py`, `src/paralax/orchestrator/pools.py`
- Test: `tests/integration/test_send_planner.py`, `tests/guardrails/test_linkedin_invite_planning.py`

**Interfaces:**
- Consumes: Tasks 1-2.
- Produces: `pools.headroom(session, account, now, *, new_chat=False, limits: AccountLimits | None = None)`;
  `send_planner.allowed_predicate(..., campaign_limits: CampaignLimits)`: when the campaign sets hours for a
  channel, they replace BOTH the pack hours and `windows_for()` (CO-006 / `Campaign.send_windows`) for that
  channel; unset keeps today's intersection. Weekend/Friday constants (`WEEKEND_DAYS`, `FRIDAY`, `FRIDAY_LAST`)
  read the resolver. Pacing: the campaign's gap range per channel, never below the account's
  `min_gap_seconds`. One shared planned counter per account; each message admitted against its own campaign's
  per-day.

- [ ] **Step 1: Write the failing tests:**
  - `test_two_campaigns_share_the_account_week`: campaigns A and B on one LinkedIn account, account
    `invites_per_week = 30`, A per-day 25, B per-day 25, 20 already sent by B this week -> the planner admits
    at most 10 across A and B today.
  - `test_campaign_hours_replace_co006_windows`: WhatsApp campaign hours Mon-Sun 09:00-20:00 -> a slot at
    Tuesday 13:00 is plannable (CO-006 would forbid it); unset -> not plannable.
  - `test_campaign_gaps`: whatsapp gaps `(60, 90)` -> two planned slots on one account are 60-90 s apart and
    never below the account `min_gap_seconds`.
- [ ] **Step 2: Run** `uv run --no-sync pytest tests/integration/test_send_planner.py tests/guardrails/test_linkedin_invite_planning.py -q`. Expected: new tests FAIL.
- [ ] **Step 3: Implement.** Thread `limits` through `_account_state`, `headroom`, `choose_account`.
- [ ] **Step 4: Run** step 2's command and `uv run --no-sync pytest tests/integration -q`. Expected: PASS.
- [ ] **Step 5: Commit** `"Planner: campaign hours and gaps, shared account counts"`

---

### Task 5: WhatsApp warm-up, email inboxes, retired raises

**Files:**
- Modify: `src/paralax/orchestrator/warmup.py`, `src/paralax/services/email_inboxes.py`,
  `src/paralax/orchestrator/account_health.py`
- Test: `tests/integration/test_account_health.py`, `tests/guardrails/test_email_deliverability.py`, new cases in
  `tests/integration/test_send_planner.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `warmup.gate_reasons(...)` and `new_chats_left(...)` honour `mode == "full"` (no steps, no hold, no
  50 ceiling; `whatsapp_new_chats_per_day` or `current_daily_volume` applies). The 24 h reconnect wait and the
  timelock stay in both modes. `email_inboxes.check_form` no longer refuses > 50 (returns a warning instead);
  the domain cap = sum of its inboxes' effective `email_per_inbox_per_day`. `account_health.maybe_propose_raise`
  and `warmup.maybe_propose_warmup_raise` stop proposing (return `None`); `throttle`/`rest` unchanged.

- [ ] **Step 1: Write the failing tests:**
  - `test_full_mode_number_has_no_ramp_but_keeps_the_reconnect_wait`: full mode, connected 2 days ago ->
    60 new chats allowed when set to 60; reconnected 2 h ago -> blocked.
  - `test_inbox_above_50_saves_with_a_warning`.
  - `test_no_volume_raise_proposals`: the conditions that raised a CO-016 proposal before raise none now.
- [ ] **Step 2: Run** those files. Expected: new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the files and the guardrail suite. Expected: PASS.
- [ ] **Step 5: Commit** `"WhatsApp and email: warm-up mode and volumes from the account's limits"`

---

### Task 6: Send-only campaigns use the same limits

**Files:**
- Modify: `src/paralax/domain/send_only.py`, `src/paralax/orchestrator/send_only.py`, `src/paralax/services/send_only.py`
- Test: `tests/guardrails/test_send_only_rules.py`

**Interfaces:**
- Consumes: Tasks 1-4.
- Produces: `per_day_max()` removed; `check_settings` has no 25 ceiling (warning instead). Days/start/end
  come from `campaign_limits(campaign).hours["linkedin"]` when set, else `options["send_only"]`. Gap floor
  `GAP_FLOOR_MINUTES = 3` becomes a warning. `EARLIEST`/`LATEST` = the legal floor. 1 January stays a default
  holiday, removable.

- [ ] **Step 1: Write the failing tests:**
  - `test_existing_send_only_settings_still_apply`: the DubiCars shape (`options["send_only"]` = per_day 25,
    Mon-Sun, 08:00-21:00, gaps 20-40, no `limits`) -> identical `allowed_at` and per-day results to today.
  - `test_per_day_above_25_saves`: per_day 30 saves; sends still stop at the account's `invites_per_day`.
- [ ] **Step 2-4:** run `uv run --no-sync pytest tests/guardrails/test_send_only_rules.py -q`; FAIL, implement, PASS.
- [ ] **Step 5: Commit** `"Send-only: no fixed ceilings; hours from the campaign's limits"`

---

### Task 7: The other copies of the rules

**Files:**
- Modify: `src/paralax/agents/conversation_manager/timing.py`, `src/paralax/services/send_schedule.py`,
  `src/paralax/services/silent_leads.py`, `src/paralax/agents/contact_finder/inline.py` (`LI_CAP`),
  `src/paralax/agents/channel_strategist/checks.py` and `engine.py` (Friday 11:30 and 09-18)
- Test: the existing tests of each module; add one case each where a campaign value differs.

**Interfaces:**
- Consumes: `campaign_limits(campaign)` (Task 1). Agents' code reads through `AgentContext`'s campaign.

- [ ] **Step 1:** For each module, add a test that a campaign with whatsapp days all week (or `profile_reads_per_day = 20`
  for `LI_CAP`) changes its result; unset keeps today's result.
- [ ] **Step 2-4:** run each module's tests; FAIL, replace the hard-coded value with the resolver, PASS.
  Channel strategist eval hard checks stay on the defaults (no testset edits).
- [ ] **Step 5: Commit** `"Every copy of the hours and caps reads the resolver"`

---

### Task 8: The settings UI with recommendations

**Files:**
- Create: `src/paralax/web/templates/_limits_card.html`, `src/paralax/web/routes/limits.py`, `src/paralax/services/limits_form.py`
- Modify: `src/paralax/web/templates/campaign_detail.html`, `campaign_send_only.html`, the campaign-start flow
  template, `accounts.html` (the 688857d Skip warm-up form becomes the Mode control), `src/paralax/web/app.py`
  (router), `src/paralax/web/static/app.css`
- Test: `tests/web/test_limits_card.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `POST /campaigns/{id}/limits` (campaign settings) and `POST /accounts/{id}/limits` (account
  settings), admin only, CSRF, each logs `campaign.limits_changed` / `sending_account.limits_changed` with
  before/after. `services/limits_form.parse(form) -> (values, errors)`: empty field -> key removed (default).
- The card: under the campaign's account(s), an "Account: Harman Manik, also used by: <campaign names>"
  block with Mode (warm-up / full sending) and the account fields; then "This campaign" fields. Every field
  shows its current default and "Recommended: X - <one-line reason>" from `RECOMMENDED[(channel, mode)]`; a
  "Use recommended" button per group fills the inputs server-side (a POST with `use_recommended=<group>`,
  no inline script: the CSP is `'self'` only). Warnings from `warnings_for` show beside the field after save.
  Members see values read-only.

- [ ] **Step 1: Write the failing tests:**
  - `test_admin_sets_account_mode_full_from_the_campaign`: POST -> account `config["limits"]["mode"] == "full"`,
    event logged, page shows "also used by" with the other campaign's name.
  - `test_use_recommended_fills_full_mode_linkedin`: -> `invites_per_day == 25`, `invites_per_week == 80`,
    `daily_actions == 50`.
  - `test_legal_floor_error_shows_and_nothing_saves` (`22:00` end).
  - `test_member_cannot_change_limits`.
  - `test_recommendations_are_shown`: the page contains "Recommended:" for every field.
- [ ] **Step 2-4:** `uv run --no-sync pytest tests/web/test_limits_card.py tests/web/test_account_pause.py -q`; FAIL, implement, PASS.
  Update `test_owner_skips_the_linkedin_warm_up` to the Mode control (owner-approved change of an own test).
- [ ] **Step 5:** Check it in the browser preview (`preview_start` the web server; campaign page and Accounts),
  screenshot both modes.
- [ ] **Step 6: Commit** `"Campaign builder: sending limits with recommendations"`

---

### Task 9: Decision record, CLAUDE.md, guardrail pins

**Files:**
- Create: `docs/decisions/2026-12-12-campaign-limits.md`
- Modify: `CLAUDE.md` ("Rules that must not be broken": these become "defaults the owner can change per
  campaign/account, inside 08:00-21:00 Dubai"; list what stays locked), `docs/compliance/UAE_PACK.md`,
  `docs/decisions/2026-12-12-linkedin-warmup-skip.md` (superseded note), the guardrail tests whose docstrings
  say a number is locked (they now pin the number as the default).

- [ ] **Step 1:** Write the decision record: the owner's words, the account/campaign split, shared counts, the
  legal floor, what stays locked, the per-company read change (now across campaigns), retired volume raises.
- [ ] **Step 2:** Run the whole suite: `uv run --no-sync ruff check src tests; uv run --no-sync pytest -q`.
  Expected: all pass except `tests/integration/test_safety_check.py::test_defaults_and_missing_keys_fail`
  (fails only from the laptop's `.env` AI key; passes in CI).
- [ ] **Step 3: Commit** `"Record the campaign-limits decision; locked rules list updated"`
- [ ] **Step 4:** Ask the owner before pushing. After the push, watch CI on both repos until green.
