# Sending limits become campaign settings (owner, 12 Dec 2026)

## Why

The owner: "We don't need that kind of hard limit to be set anywhere, not even on WhatsApp or email ... they're
going to vary depending on the campaign and what exactly we are doing. I should be able to decide those when
I'm building the campaign." Trigger: Harman's long-used LinkedIn account was held to ~5 requests a day by a
new-account warm-up while the campaign was set to 25 a day.

## Goals

- Every pace limit below is a value on the campaign, prefilled with today's value, editable by an admin when
  building or running the campaign.
- No upper ceiling in code. Above a known platform danger line the page warns, and still saves.
- One resolver is the only place these values are read; every copy of a rule (pack, planner constants,
  send-only domain, channel strategist) reads through it, so they can't disagree.

## Non-goals / anti-goals

- Not touched (these are not pace limits, they stay locked): do-not-contact and STOP at any hour; pausing an
  account on any platform warning; evidence-only claims; saying it's automated if asked; never sending from
  `PARALAX_NEVER_SEND_FROM`; GO LIVE only by an admin on Home; no time promises in drafts; the outbox's
  never-resend rule; the go-live hold.
- Failure even if it works: a campaign with no limits set behaving differently from today. Unset = today's
  behaviour, exactly.
- No agent may change these values (agents already can't propose `campaign.*` keys; keep it that way).

## Decisions (the owner's)

1. Groups moved (all four): warm-ups and daily volumes; LinkedIn invite and reading caps; WhatsApp per-person
   limit; days and hours.
2. Shared counts: a campaign's limit is checked against **everything** on the account or to the person, across
   all campaigns. Example: A says 80 invites a week from Harman's account, B already sent 50 -> A may send 30.
   The sending campaign's own numbers decide; another campaign's numbers don't apply to it.
3. Legal hours floor stays: every send is inside 08:00-21:00 Dubai whatever the campaign says (TDRA: nothing
   21:00-07:00). First-message hours outside 09:00-18:00 save with a warning that they are outside Cabinet
   Resolution 56/2024. STOP is honoured at any hour.
4. Throttles still apply: while an account is throttled or resting after a platform problem
   (`health.state == "throttled"` or `rested_until` in the future), its limit is
   `min(campaign value, current_daily_volume)`. Once healthy, the campaign value applies. Gate 4 `volume.raise`
   proposals (CO-016, and the WhatsApp post-week-1 raise) are retired: the campaign value is the raise.
5. WhatsApp `warmup` off removes the 10/15 steps, the hold until a raise, and the 50 new-chats ceiling (above
   50 = warning). The 24-hour wait after a number (re)connects stays, and so does the timelock.
6. Gaps become campaign settings too: per channel a min and max gap between sends (LinkedIn invites 3-10 min,
   LinkedIn messages 2-6 min, WhatsApp 3-12 min, profile reads 30-90 s; today's values as defaults). The
   locked floors (120 s LinkedIn, 20 s any) become warnings below 2 minutes, not blocks.

## Where each limit lives (owner's second pass, 12 Dec: "I want to set limits during the platform only")

The owner sets everything while building the campaign, but several campaigns can share Harman's account, and
LinkedIn judges the account, not the campaign. So there are two kinds of setting, both edited in the campaign
builder:

- **Account settings** (one value per account, shared by every campaign on it). Shown in the campaign builder
  under the chosen account, saying which other campaigns use it; changing one there changes it for all of them,
  and the same values are on Accounts. These are:
  - **Mode**: `warm-up` or `full sending`. Warm-up = the ramp (LinkedIn 10/20/35 actions a day over three
    weeks; WhatsApp 10/15/20 new chats; email waits for the inbox's warm-up date). Full sending = the account's
    own numbers from day one. Recommended: warm-up for an account new to LinkedIn/WhatsApp or connected less
    than three weeks ago, full sending for a long-used one (Harman's). Replaces the 688857d Skip warm-up button
    (that becomes "Full sending").
  - Daily actions; LinkedIn invites a day / a week / waiting; profile reads a day; reads per company a day;
    WhatsApp new chats a day; email per inbox a day; the minimum gap between any two sends from the account.
- **Campaign settings** (this campaign only): its own per day (its share of the account's day), its days and
  hours, its gaps (slower than the account's minimum only), WhatsApp messages per person, max unanswered.

Counts are always shared (decision 2): a campaign's per-day share and per-person limits are checked against
everything already sent from the account / to the person.

## Recommendations shown while setting

Every field shows "Recommended: X" with one line on why, and a "Use recommended" button per group. The
recommendation depends on the channel and the mode:

| Setting | Warm-up (new account) | Full sending (long-used account) |
|---|---|---|
| LinkedIn actions a day (requests + profile reads) | 10, 20, 35 over three weeks | 50 (about 25 requests) |
| LinkedIn invites a day / a week | follows the ramp / 50 | 20-25 / 80-100 |
| LinkedIn waiting for an answer | 100 | under 150 (withdraw old ones) |
| LinkedIn gap between requests | 5-15 min | 3-10 min (send-only: 20-40 min) |
| LinkedIn days and hours | Mon-Fri 09:00-18:00 | Mon-Fri 09:00-18:00; weekends work but look less human |
| WhatsApp new chats a day | 10 (days 1-3), 15 (days 4-7), then 20 | 20-50 |
| WhatsApp per person | 1 a day, 2 a week | 1 a day, 2 a week |
| WhatsApp gap | 5-15 min | 3-12 min |
| Email per inbox a day | 0 until the warm-up date, then 10-20 | 30-50 |
| Hours (law) | first messages 09:00-18:00, Fri before 11:30 | same |

Values are this doc's defaults; they live in one table in code (`services/campaign_limits.RECOMMENDED`) so the
page and the defaults can't drift.

## Approaches considered

- **A. One `limits` block per campaign + one resolver (chosen).** `Campaign.options["limits"]`, read by
  `services/campaign_limits.effective_limits(campaign)`, defaults = today's values. Gates get it on
  `SendContext`; planner-side functions take it as a parameter. One place to read, one place to test.
- B. Policy-table rows scoped to a campaign (how `whatsapp.max_unanswered` works today). Rejected: values
  scattered over rows, no single view to edit, hours and day lists fit badly.
- C. Keep account caps and add campaign caps on top (lowest wins). Rejected: it is today's problem; the account
  value still blocks what the owner set.
- D. Every limit per campaign only (the first draft). Rejected in the second pass: two campaigns on Harman's
  account would each set their own weekly cap, and the account's real total would be whatever the busier one
  allows. A (for campaign settings) plus account settings edited from the campaign builder fixes that.

## The limits (key -> default = today's value)

LinkedIn (`limits.linkedin`):
- `warmup` on/off, default on (10/20/35 actions a day over three weeks for an account newly connected). The
  per-account "Skip warm-up" from 688857d keeps working; either one off -> no ramp.
- `daily_actions`: actions a day on the account (sends + profile reads + searches). Default: the account's
  `current_daily_volume`.
- `invites_per_day` 25, `invites_per_week` 80 (rolling 7 days), `pending_max` 150 (21-day window).
- `profile_reads_per_day` 50, `reads_per_company_per_day` 3, `read_days` Mon-Fri, `read_hours` 09:00-18:00.
- `max_unanswered_messages` 1.

WhatsApp (`limits.whatsapp`):
- `per_person_per_day` 1, `per_person_per_week` 2 (rolling 7 days, across all campaigns and numbers; replies
  excluded, as today).
- `warmup` on/off, default on (new-number ramp from `orchestrator/warmup.py`), `new_chats_per_day` default:
  the warm-up's figure / the number's volume.
- `max_unanswered` 2 (today's Policy override keeps working; the campaign value wins when set).

Email (`limits.email`):
- `per_inbox_per_day` 50; `inbox_warmup` on/off, default on (no cold email before the inbox's
  `cold_sends_from` date). "Emails a week" stays where it is (brief).

Days and hours (`limits.hours`, per channel `whatsapp|linkedin|email`):
- `days` (default: Mon-Fri for WhatsApp and LinkedIn, Mon-Sun for email), `first_hours` 09:00-18:00,
  `friday_end` 11:30 (empty = no Friday cut), `reply_hours` 09:00-21:00, `holidays` default ["01-01"].
- STOP handling ignores hours, as today.
- Send-only campaigns keep their own page; their days and hours become these same keys (one source; see the
  calls below for `per_day`).
- Every value stays inside the legal floor of decision 3.

## What changes in code

- New `services/campaign_limits.py`: `Limits` (frozen dataclass per group), `effective_limits(campaign,
  account=None)`, `check_limits(values) -> errors` (types and ordering only, e.g. start before end; no
  ceilings), `warnings(limits) -> list[str]` (danger lines: LinkedIn > 100 invites/week or > 50 a day, WhatsApp
  > 1 a day or > 2 a week to a person, warm-up off on an account connected < 21 days ago, sending on weekends).
- Readers switch to it: `compliance/uae.py` (`allowed_now`, `_invite_limits`, `_recipient_cap`, LinkedIn
  unanswered, WhatsApp unanswered), `gates/health.py` (daily volume / budget, email warm-up, WhatsApp
  warm-up), `gates/runner.build_context` (puts `limits` on `SendContext`), `linkedin_budget` (`daily_cap`,
  `invites_left`, `account_room`, read caps and window), `pools.headroom`, `warmup.gate_reasons`,
  `send_planner` (`allowed_predicate`, weekend/Friday constants), `domain/send_only` (`per_day_max`, hours),
  `orchestrator/send_only` (`_reads_room`, `_send_room`), channel strategist's Friday check.
- Reads outside a campaign (Buyer Mapper, Contact Finder, Person Profiler) are already campaign-scoped, so they
  use that campaign's limits.
- UI: a "Sending limits" card on the campaign page (admin edits, everyone reads), grouped by channel, each
  field showing today's default and the warnings inline; the send-only page shows the LinkedIn ones.
  Saving logs `campaign.limits_changed` with before/after.
- Docs: decision record `docs/decisions/2026-12-12-campaign-limits.md`; CLAUDE.md "Rules that must not be
  broken" rewritten so these read as campaign defaults; UAE pack docs.
- Tests: the guardrail tests that pin today's numbers now pin them as **defaults** (unset campaign = today's
  behaviour) and add: a campaign value is honoured; counts are shared across campaigns; locked rules above
  still hold with every limit turned off.

## Calls made by Claude (owner may correct)

- Campaign hours replace both the pack hours and the CO-006 send windows (`Campaign.send_windows`,
  `windows_for`) for that channel. Unset keeps today's stack exactly.
- Send-only `per_day` stays the campaign's own pace (its requests only); `invites_per_day` is the account-wide
  count. The `per_day_max` 25 ceiling goes. Send-only days/hours read `limits.hours.linkedin`, falling back to
  `options["send_only"]`, so the running DubiCars campaign needs no data change. (Correction: send-only reads
  already follow the campaign's hours; they skip the weekday 09-18 read window, as intended.)
- Email: `per_inbox_per_day` default = the inbox's `current_daily_volume`; the domain cap becomes the sum of
  its inboxes' effective caps; the inbox form's 50 ceiling becomes a warning.
- Planner: `limits` is threaded through `_account_state`, `pools.headroom`, `choose_account`, `account_room`;
  one shared planned counter per account, each message admitted against its own campaign's cap. Lowering a
  limit mid-day leaves planned slots; the send gate catches them.
- Other code copies route through the resolver too: `conversation_manager/timing.py`,
  `services/send_schedule.py`, `services/silent_leads.py`, `contact_finder/inline.py` `LI_CAP`, the Accounts
  read-cap display, the channel strategist hard check. Knowledge-base yaml (wave `working_days`, CO-006 in
  `defaults.yaml`) is NOT edited, so no agent needs re-evaluating; wave timing is cadence, not a send limit.
- Per-company profile reads count by company across campaigns (decision 2). This is the one intended change
  to default behaviour, noted in the decision record.
- LinkedIn's own reported figures (`platform_limit`, e.g. remaining invites) still apply: they are what the
  platform will accept, not our rule.

## Left to the builder

- Exact field layout of the card; how day lists and hours are entered.
- `daily_actions` default reads the account each time (unset follows the account).
