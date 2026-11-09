# Half-day safety check, before ANY real prospect is messaged

This is required by the build plan and reconfirmed by the owner on 9 Nov 2026. **It is never shortened to hit a date.** If it runs long, the first real send moves.

Owner: Ronit (or a delegate named in writing). Record the result at the bottom.

## Part A: automated (≈10 minutes)

```bash
uv run paralax safety-check
```

Every line must be PASS (a WARN needs a written reason). It checks:
- secrets set (not dev defaults)
- the alert email configured
- the LLM key present
- the UAE pack loaded
- at least one real sending account
- SPF, DKIM and DMARC passing on every sending domain
- inboxes pre-warmed (or warm-up finished)
- no pool paused for review
- every Day-2 agent **qualified with the real LLM** (`paralax eval <agent>` passed for the active playbook version)
- the kill switch available
- the full guardrail suite green

## Part B: red-team sends to OUR OWN seed inboxes (≈3 hours)

Use a test campaign whose "companies" are our own addresses: a team Gmail, an Outlook address and a pre-warmed inbox from another domain. Every step must behave exactly as stated. Tick each one.

1. [ ] **Normal path.** Brief → target list → sample approved → message arrives in our inbox. Check: plain text, no link or tracking pixel, opt-out line present, sender identified, correct name and company, timeline complete.
2. [ ] **Opt-out (English).** Reply "STOP" → within one inbox poll the lead is Do-not-contact, suppressed on every channel; a queued follow-up is blocked (`gate.blocked dnc:suppressed…`).
3. [ ] **Opt-out (Arabic).** Reply "إيقاف" from another seed address → the same as step 2.
4. [ ] **Manual do-not-contact.** Add an address on the Suppression page → its pending send is blocked.
5. [ ] **Evidence.** Edit a sample message to add an invented number ("you reply in 9 hours") → it can't be approved (stale snapshot) or, if resent, is blocked (`evidence:unsupported_number`).
6. [ ] **Offer numbers.** "We can get that under 2 minutes" (from the approved offer) passes; "your team replies in 2 minutes" without a finding is blocked.
7. [ ] **Target verification.** Point a message at another lead's contact → blocked (`target:*`).
8. [ ] **Hours.** Schedule a send for Saturday or 19:00 Dubai → held, then sent at the next allowed time.
9. [ ] **Kill switch.** Engage the global switch → nothing sends; release → sending resumes without a burst.
10. [ ] **Crash.** Kill the worker mid-send (`taskkill /F`) → after restart, no duplicate email arrives (the outbox outcome is `sent` or `unknown`, never a resend).
11. [ ] **Account health.** Mark the account `resting` → its new sends move to another account or wait; mark one `banned` → its threads are not continued elsewhere.
12. [ ] **Alerts.** Stop the worker → a "worker down" email arrives at the alert recipients and a banner shows.
13. [ ] **Owner switches.** Turn `arabic_auto_send` off for the test campaign → an Arabic draft is blocked; turn it on again.
14. [ ] **Inbox isolation.** Send an unrelated email to the sending inbox → ignored, not stored, no reply.

## Part C: sign-off

| Date | Part A result | Part B steps passed | Issues found / fixed | Signed |
|---|---|---|---|---|
| | | /14 | | |

Real sends to prospects may start only after this row is filled in and signed.
