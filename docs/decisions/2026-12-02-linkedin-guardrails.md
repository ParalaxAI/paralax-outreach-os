# Owner decision, 2 Dec 2026: LinkedIn guardrails for a permanent account

**Why.** The LinkedIn account connected through Unipile is the founder's own, with Sales Navigator. Losing it is permanent. Losing an email inbox or a WhatsApp number is not. So LinkedIn gets the strictest rules in Paralax.

An audit on 2 Dec found that several guardrails existed only in the playbook:
- a platform warning didn't pause the account;
- the invite caps were never applied, because the setting names didn't match;
- there was no warm-up and no pacing;
- reads ran in testing mode, at any hour;
- the inbox was polled every minute.

All of this is now enforced in code and locked by guardrail tests. These rules are LOCKED: agents can't propose changes to them.

| Rule | Value | Where |
|---|---|---|
| Owner pause | A **Pause** button on Accounts. While paused, the account gets no sends, no reads, no inbox checks and no provider health calls. Only the owner's **Resume** clears it. | `services/account_controls.py`, `chat_poll.py`, `account_health.check_provider` |
| Any platform warning, limit or refusal (401/403/422/429 from LinkedIn via Unipile), on a send or a read | Pause the account at once and raise a critical alert. A human resumes it. | `queue._pause_account` (finds the account by its Unipile id), `BudgetedProfileReader` |
| Unipile status anything other than fully OK | Pause the account | `account_health.check_provider` |
| Connection requests | At most **25 a day** (owner, 10 Dec 2026, was 15: `2026-12-10-send-only-campaigns.md`) **and 80 a week**, or LinkedIn's own figure if that is lower. At most **150 waiting** for an answer (sent in the last 21 days). | `compliance/uae.py` `_invite_limits`, `gates/runner._linkedin_pending_invites` |
| Messages after a connection | At most **1 without a reply**: no chasing | `compliance/uae.py` (`linkedin_max_unanswered`) |
| Warm-up for an account new to Paralax | **10** actions a day in week 1, **20** in week 2, **35** in week 3, then its full volume (60). The clock starts at Connect LinkedIn, or at the first Resume for an account connected before this rule existed. | `linkedin_budget.daily_cap` (budget, send gate, pools) |
| Pacing | Invitations **3–10 min apart**, messages **2–6 min apart**, never closer than 2 min. Weekdays 09:00–18:00 Dubai; Friday only before 11:30. Never a batch released at once. | `send_planner` (LinkedIn is now a planned channel) |
| Profile reads | **None in testing mode** unless the campaign switch `linkedin_reads_in_testing` is on. **Weekdays 09:00–18:00 Dubai** only. At most **3 people per company a day**. A random **30–90 s** pause between two reads. Still within 50 a day and the one daily budget. | `linkedin_budget.reserve_profile_read` |
| Inbox checks | Every **15 min**, weekdays 08:00–20:00 Dubai, most recent **2 pages** (100 chats) only. The first-connect snapshot is unchanged. | `chat_poll` |
| Acceptance rate | Measured from our own invitations sent 7–90 days ago. Below **30%**, invitations are throttled. Below **20%**, the account rests for 7 days and you're alerted. Both apply only once 50 invitations have had a week to be answered. | `account_health.refresh_linkedin_acceptance` → existing CO-053 rules |

**Tests changed to match these rules** (the owner's decision changes the expected behaviour; no test was loosened):
- `tests/unit/test_compliance_uae.py::test_linkedin_invite_limits` now uses platform limits below the owner caps.
- The `tests/guardrails/test_linkedin_budget.py` tests read 50 people at one company to test the 50 cap, so the 3-per-company rule is lifted in that file only (it's tested in `test_linkedin_read_rules.py`). Their day-rollover reads moved from 00:00 to 09:00.
- `tests/agents/person_profiler/test_integration.py` re-reads on a Monday instead of a Sunday.
- `tests/integration/test_chat_sends.py::test_last_inmail_credit_then_blocked` waits 10 minutes between two sends.

**Rehearsal (`paralax linkedin-rehearsal`, added the same day).** Three simulated days on a fake LinkedIn, through the real planner, send gates and outbox, in a scratch database (never the real one or Unipile). It prints what each person receives, the send times and gaps, every block and its reason, the pause after a LinkedIn warning, and what testing mode refuses. `tests/integration/test_linkedin_rehearsal.py` checks each guardrail in its report.

**Found by the rehearsal and fixed:** the planner booked up to the account's 60 actions a day, so connection requests 16 and up reached the send gate and were **blocked for good** instead of waiting. The planner now books requests only within what is left today, this week and under the 150-waiting cap (`linkedin_budget.invites_left`). The rest stay approved and go out the next working day. The gate still checks the same caps at send time. Locked by `tests/guardrails/test_linkedin_invite_planning.py`.

**Not done yet:**
- **Withdrawing invitations unanswered after 21 days.** This needs Unipile's withdraw call. Until then, the 150-pending cap stops new invitations instead.
- **Checking "already connected or invited" before inviting.** LinkedIn's refusal is treated as a permanent failure for that person, so nothing retries it.
- **Reading Unipile's per-invite "usage" figure.**
