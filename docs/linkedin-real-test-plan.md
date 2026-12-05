# LinkedIn real test: plan (5 Dec 2026)

Goal: check that Paralax can really send a LinkedIn invitation and a message from Harman's account, and read
the reply back, without touching any real prospect.

Owner decision (5 Dec 2026): test sends to our own test profiles may go out on any day, at any hour. The
weekday 09:00–18:00 Dubai rule stays for real campaigns.

## Before you start

1. Pick 1–2 test profiles: people on our side (e.g. a teammate) who **are not yet connected** to Harman and
   who know a test invite is coming.
2. Put their profile URLs in the laptop `.env` (plus `UNIPILE_API_KEY` if it isn't there), comma-separated:
   `OWNER_TEST_LINKEDIN=https://www.linkedin.com/in/<slug1>/,https://www.linkedin.com/in/<slug2>/`
3. Check Harman's LinkedIn is **Active** on the Accounts page.
4. Optional but recommended: set the Unipile proxy to the UAE first (it currently shows India).

## The command

`paralax linkedin-test` runs on the laptop straight against Unipile. No server deploy needed. It only works
for profiles in `OWNER_TEST_LINKEDIN`; any other recipient is refused.

| Step | Command | What should happen |
|---|---|---|
| 1. Check | `uv run --no-sync paralax linkedin-test check --to <url>` | Shows the name, and whether they are connected / invited. Sends nothing. |
| 2. Invite | `uv run --no-sync paralax linkedin-test invite --to <url>` | One invitation with a short note (no pitch, no link, "Paralax", opt-out). Refused if already connected or already invited. Max 2 test invites a day. |
| 3. Accept | (the test person accepts on their phone) | — |
| 4. Check again | `... linkedin-test check --to <url>` | Now shows "connected". |
| 5. Message | `... linkedin-test message --to <url>` | One test message. Refused if not connected, or if our last message has no answer yet. |
| 6. Reply | (the test person replies anything) | — |
| 7. Read replies | `... linkedin-test replies` | Shows the reply text. |

## Pass if

- The invite arrives with the right note, and shows in Harman's "Sent invitations".
- The message arrives after acceptance, and the reply is read back.
- Sending to a URL not in `OWNER_TEST_LINKEDIN` is refused.
- A second message before a reply is refused.
- No LinkedIn warning appears on Harman's account. **If one does: stop and pause the account on Accounts.**

## Not covered by this test

- The full campaign path (Copywriter, Gate 3, send planner). That runs when the real campaign starts.
- Withdrawing old invitations, and the "already connected" check inside the main campaign flow (not built yet).

## Status

- Built (laptop only, not committed, not pushed, **no redeploy needed**): `orchestrator/linkedin_owner_test.py`,
  the `paralax linkedin-test` command, and the guardrail tests `tests/guardrails/test_linkedin_owner_test.py`.
- The laptop `.env` also needs `UNIPILE_API_KEY` (same key as the server; copy it yourself from the Unipile
  dashboard, never paste it in chat). Without it the command says so and sends nothing.
- If `check` shows "unknown" for Connection, LinkedIn didn't return the relationship field: tell Claude, the
  message step stays refused until that is fixed.
