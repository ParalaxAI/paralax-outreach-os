# WhatsApp automation demo (about 12 minutes)

Safe by design: parts 1–3 use a simulated WhatsApp on a simulated clock (nothing real is sent). Part 4 is the only
real send, and it goes only to the number in `OWNER_TEST_WHATSAPP`.

## Before you start
- Dashboard running at http://127.0.0.1:8000 (login with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env`).
- Testing mode is on (banner "Testing mode: not live"). It stays on for the whole demo.

## 1. The story in one sentence (30 s)
"You describe who you want to reach and what you offer. Agents research each company, measure how fast it answers a
buyer, write one honest message per person, and send it on WhatsApp with human pacing. Replies are read, sorted and
either answered or handed to you. Safety rules are enforced in code, not left to the agents."

## 2. A full sending day, simulated (4 min)
```bash
uv run --no-sync paralax whatsapp-dry-run --seed 7 --date 2026-11-11
```
Point at the output as it scrolls:
- **36 first messages**, approved through the sample check, released to the planner.
- **Two numbers, warm-up caps** (10 and 15 new chats a day), random 3–57 minute gaps, never in a burst.
- **Blocked by the send gates** (the safety net): a Saudi number (no compliance pack), a company on the
  do-not-contact list, a number whose daily volume is used up.
- **Simulated replies:**
  - "STOP" → company added to do-not-contact on every channel, sending to it stops at once, no reply sent.
  - "Can someone call me tomorrow morning?" → classified as a meeting request, the draft promises no time
    ("will get back to you personally during working hours"), and a task goes to you.
  - "Is this an automated message?" → answers truthfully that it is automated, says where the number was found, hands over.
  - "How much does it cost?" → holds the line, never quotes a price, task to you.
- **Weekend section:** no messages Saturday or Sunday, not even replies; Saturday's reply goes out Monday 09:00,
  paced. STOP is honoured at any hour.

## 3. What you control, on the dashboard (4 min)
1. **Home → Go live.** "Nothing reaches a real company until I type GO LIVE here." Show the banner and the typed confirmation.
2. **Approvals → Enquiry scripts.** The 7 mystery-shop scripts exactly as a company would see them, in English and
   Gulf Arabic, each needing your approval. Show A3 (Arabic) and A4 (evening, off until you decide).
3. **Approvals → Message samples / Target lists** (any pending item): "I approve the list and a sample before a batch is released."
4. **Accounts:** the numbers, their daily caps and warm-up stage. Mention the emergency stop on Home.
5. **Results** page: a card per agent, "Not enough data yet" is shown honestly instead of fake numbers.

## 4. A real message to a real phone (3 min, needs your number connected)
Set `OWNER_TEST_WHATSAPP=+971…` in `.env` (your mother's number, with her permission), connect your number under
Accounts → Connect a WhatsApp number (scan the QR), then:
```bash
uv run --no-sync paralax whatsapp-test send --kind outreach
uv run --no-sync paralax whatsapp-test replies
```
She gets one fixed test message ending "Reply STOP to opt out". Ask her to reply; `replies` shows her answer. It cannot
send to any other number, stops on STOP, and does nothing at weekends.

## If asked
- **"Is this allowed?"** Messages go only to businesses' own published WhatsApp numbers; opt-out line on every message;
  UAE hours; a lawyer review is still planned before scaling.
- **"Does the AI make things up?"** Every claim must cite a finding with a source; numbers are checked in code.
- **"Can it pay, negotiate or book?"** Never. It says truthfully that it is automated if asked.
- **Honest status:** all 12 agents are built and tested on test data; the real-model scoring is below the pass mark
  for every agent, so it runs in testing mode until they pass. Say this up front.
