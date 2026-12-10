# Owner decision, 10 Dec 2026: send-only LinkedIn campaigns

**Why.** Since 8 Dec the DubiCars connection requests have gone out from a laptop script
(`orchestrator/dubicars_linkedin.py`, run by hand). The owner wants this inside Paralax: a campaign kind that skips
research and just sends LinkedIn connection requests to a list he provides, at a pace he sets and can change, with
every send gate still in force. It replaces the laptop sender.

## Decisions

| # | Decision | Where in code |
|---|---|---|
| D1 | LinkedIn connection requests: at most **25 a day per account** (was 15), for every campaign. 80 a week, 150 waiting for an answer and the 21-day window are unchanged. | `compliance/uae.py` (`owner_invites_per_day`), `linkedin_budget.invites_left` |
| D2 | A send-only campaign chooses its own **days (weekends allowed)** and **hours inside 08:00–21:00 Dubai**. Friday still ends at 11:30; nothing on 1 January. Every other campaign keeps LinkedIn to Mon–Fri 09:00–18:00. Profile reads for a send-only campaign follow its days and hours (still at most 50 a day per account and 3 people per company a day, none while the go-live hold is on). | `domain/send_only.allowed_at`, `compliance/uae.py` (`_send_only_hours`), `orchestrator/send_only` |
| D3 | One LinkedIn profile, two accounts: merge the new row into the old one (history, warm-up date, counters and chats kept; the old Unipile id replaced by the new one; stale "disconnected" alerts resolved). Connect LinkedIn moves the old account to the new Unipile id when the old id is refused for auth reasons (401/403/404), not only when Unipile no longer lists it; the profile is matched by handle or LinkedIn member id (ACoAA…). Admins get **Merge into…** on Accounts, with a confirm step (type MERGE). The merged account keeps the **old** row's warm-up start date. | `services/linkedin_connect.py` (`register_linkedin_account`, `merge_accounts`), `web/routes/accounts.py` |
| D4 | In send-only campaigns the "≥85% similar to another message to the same company" content rule does not apply (the owner writes one template for everyone). Every other content and compliance check still applies. | `orchestrator/gates/content.py` |
| D5 | The go-live hold is unchanged: while it is on, no send-only request is sent and no profile is read; the send-only page says so. There is still only one way to go live (Home, type GO LIVE). | `orchestrator/send_only.before_send`, `PlannerState.admit`, health gate |

## How a send-only campaign works

- **Create:** Campaigns → New campaign → "Just send LinkedIn connection requests". The campaign gets
  `options.mode = "send_only"` and default settings; it never queues `research.start`, has no brief to fill in
  and refuses company imports.
- **Settings** (`options.send_only`): account, requests a day (1–25, default 15), days (default Mon–Fri), from/to
  (default 09:00–18:00, inside 08:00–21:00), gap between requests (default 20–40 min, never under 3), optional
  finish-by date, note template (`{First}`, `{Company}`; "Hey there" for a company/owner account) and the note
  length (default 200, at most 300). The page projects the finish date from today's position, the account's caps
  (25 a day, 80 in 7 days, warm-up) and the hours, and says what per-day rate a finish-by date would need.
- **Upload** (.csv, .xlsx or .zip, 25 MB): two steps. Preview reads the file and shows what would be added, the
  duplicates, the rows missing details, the do-not-contact matches and every note that fails a check (with the
  reason in plain words). Add applies the previewed file. LinkedIn links are normalised and de-duplicated; a
  re-upload adds only people not already in the campaign. Rows marked sent are recorded as sent from the chosen
  account without a provider call (they count towards the caps and are never asked again); skipped rows are
  recorded as skipped; connected rows also mark the person as connected. Zip files: unsafe paths are refused,
  `__MACOSX` and hidden files ignored; other documents are stored as campaign attachments (admin download only).
- **Start** is the approval: it creates an approved brief limited to LinkedIn, puts every company in the approved
  target list, releases the batch and approves all notes, pinned to the chosen account.
- **Sending** goes through `message.send`, all 9 send gates and the outbox, as every other message. The send
  planner paces send-only campaigns by their own settings (per day, days, hours, gap, rank order, one person per
  company a day). Just before a request, the person's profile is read once (paced, counted as a profile read): already
  connected, a request already waiting or no profile → skipped; the LinkedIn member id is stored for the request.
  When LinkedIn refuses the account (401/403/404) the account and the campaign pause and a critical alert is raised.
  Once anyone at a company accepts or replies, the rest of that company is held.
- **Pause / Resume** puts planned requests back in the queue and stops the planner for this campaign.

## Things to know

- **The note must say who it is from.** The compliance pack's sender check needs "Paralax" or the account's
  display name in every note. Notes like "Hi Omar, …, Harman" pass only if the account's display name is "Harman";
  the preview flags notes that fail.
- Requests marked sent in the list with no "Sent at" date count as sent at upload time, so they use today's caps.
- The previewed file is kept in the blob store until it is added (or replaced by another preview).

## Laptop handover

1. Stop the laptop sender (`orchestrator/dubicars_linkedin.py`) after its last run of the day.
2. Export its progress (the list with Status sent/skipped/connected and Sent at) as .csv or .xlsx.
3. Create the send-only campaign, choose Harman's LinkedIn account, set the pace, upload the export, check the
   preview (already-sent rows show as recorded), Add, then Start.

## Tests changed to match these decisions (no test was loosened)

- D1: `tests/guardrails/test_linkedin_invite_planning.py` (25 scheduled), `tests/unit/test_compliance_uae.py`
  (cap at 25) and `tests/integration/test_linkedin_rehearsal.py` ("Sent: 25"). The rehearsal scenario has 30
  invented people instead of 20 so that Monday still goes past the daily cap.
- New: `tests/guardrails/test_send_only_rules.py` (D1, D2, D4, D5), `tests/unit/test_send_only_domain.py`,
  `tests/integration/test_send_only.py`, `tests/web/test_send_only_pages.py`,
  `tests/web/test_linkedin_account_merge.py` (D3), `tests/e2e/test_send_only_days.py`.

## Two more owner decisions (10 Dec 2026, after the build)

- **D6. Connection notes need not name the sender.** A LinkedIn connection request already shows who sends it (name, photo, profile), so the UAE pack's sender identification (`"Paralax"` or the account's display name in the text) no longer applies to `connection_note`s (`UAE_RULES["sender_identification"]["connection_note_exempt"]`). LinkedIn chat messages, WhatsApp and email still must name the sender. Guardrail: `tests/unit/test_compliance_uae.py::test_only_connection_notes_skip_naming_the_sender`.
- **D7. Rehearsal scenario.** The owner approved growing the LinkedIn rehearsal's invented people from 20 to 30, so a day can reach the new 25 cap.

## Fix found while checking the DubiCars list

A number inside the prospect's own name ("AK7 Motors", "777 Cars Trading", "4Matic Motors", "A1 Luxury Cars") was read by the evidence check as an unproven number. It is a name, not a claim, so the evidence check now ignores digits inside a prospect name it was given; any other number still needs a finding. All 182 DubiCars notes now pass the platform's note checks.
