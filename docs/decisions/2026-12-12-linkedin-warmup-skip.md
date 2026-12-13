# Skip the LinkedIn warm-up for an account already in use (owner, 12 Dec 2026)

> Superseded the same day by `2026-12-12-campaign-limits.md`: the Skip warm-up button became the account's Mode
> setting (warm-up / full sending / automatic) in the campaign builder and on Accounts.

**Decision.** The owner wants the DubiCars send-only campaign to run at its own pace (25 a day, every day,
08:00-21:00 Dubai, 20-40 minutes apart) from Harman's account, which is a long-used personal account, not a new
one ("harman's acc is already warmed up"). The locked warm-up (10, 20, 35 actions a day over three weeks) is
for an account *new* to LinkedIn activity, so an admin may now mark a LinkedIn account as already warmed up on
Accounts ("Skip warm-up") and set its daily actions, 1 to 50.

**What changes.** `linkedin_budget.daily_cap` returns the account's own daily volume when
`health["linkedin_warmup_waived"]` is set. Only an admin can set it, and it is recorded as the event
`sending_account.warmup_waived`. 50 is the most: a request to a new person also uses one profile read, so 50
actions is about 25 requests, the daily invite cap.

**What does not change.** 25 invitations a day, 80 in 7 days and 150 waiting (UAE pack); 50 profile reads a
day; pacing; a platform warning pauses the account; new accounts still warm up unless the owner says otherwise.
With 80 in 7 days the campaign averages about 11 requests a day over a week even when a day allows 25.
