# Run a WhatsApp campaign from scratch, and show it

Two ways, same dashboard, same agents, same safety checks:

| | **Showcase (recommended for demos)** | **Real campaign (testing mode)** |
|---|---|---|
| Companies | Fictional UAE dealers (test data) | Real, from OpenStreetMap (free, no key) |
| Research and measured results | Provided by the demo world | Real websites; needs a measured result per company (see "Why a real run stops") |
| WhatsApp | **Real**: your connected number | Real: your connected number |
| Where messages go | **Only to `OWNER_TEST_WHATSAPP`**, prefixed `[TEST, not sent to <company>]` | Same |
| Hours | Any time (demo only) | 09:00-18:00 Mon-Fri Dubai |
| AI writer | Scripted (reliable) | Real model |

Nothing ever reaches a company until you click **Go live** on Home and type GO LIVE.

## A. Showcase: start to finish (about 10 minutes)

One-time setup (already done on this laptop): `.env` has `OPENAI_API_KEY`, `OWNER_TEST_WHATSAPP` (your test phone) and the WAHA
keys; your own WhatsApp number is connected under Accounts of the real dashboard.

1. **Build the demo database** (any time, resets it):
   ```bash
   uv run --no-sync paralax demo-whatsapp prepare
   ```
2. **Open two terminals:**
   ```bash
   uv run --no-sync paralax web --database-url sqlite:///var/demo_wa.db --port 8001
   uv run --no-sync paralax demo-whatsapp run
   ```
   Browse to http://127.0.0.1:8001 and sign in: `demo@paralax.local` / `demo-password`. The banner says **Testing mode: not live**.
3. **Start the campaign.** Campaigns, New campaign. Use this brief and tick **WhatsApp only**:
   - Problem: *Car dealers lose buyers because WhatsApp enquiries wait hours for a first reply*
   - Offer: *WhatsApp lead handling for dealers: first reply in under 2 minutes, in English and Arabic*
   - Area: *Dubai and Sharjah*, sender name *Ali* (or yours)
4. **Approvals, Brief: Approve.** The agents start. Watch the campaign page: companies found, scored, researched, reports built.
5. **Approvals, Target list: Approve** (check the companies and why each was picked).
6. **Approvals, Message samples: read the drafts, Approve.** Each cites its evidence and ends "Reply STOP to opt out".
7. **Look at your phone.** Messages arrive spaced out (human gaps), each starting `[TEST, not sent to <company>]`. Up to 10 a day.
8. **Reply on your phone** to one of the test messages (e.g. "How much does it cost per month?", or "STOP"). Your reply is treated as
   a reply from the company named in the `[TEST, not sent to ...]` message you answered last: it appears on the **Replies** page,
   the company is paused, and the Conversation Manager classifies it. A pricing or "are you automated?" question becomes a task
   for you; an answer, if one is allowed, is delivered back to your phone the same way. (Allow a minute: replies are read
   when the worker next checks the chat.) For the full set of reply cases at volume, run:
   ```bash
   uv run --no-sync paralax whatsapp-dry-run --seed 7 --date 2026-11-11
   ```
9. **Show:** Home (Go live switch, emergency stop, system health), Accounts (your number's caps), Results, a company's timeline.

### What to say
"Describe who to reach and what you offer. Agents find and research companies, measure how fast each answers a buyer, write one
honest message per company with evidence, and send it on WhatsApp with human pacing. Replies are classified and answered or
handed to me. The safety rules are code: opt-out, evidence, hours, caps. Nothing goes live until I type GO LIVE."

**Say this up front:** the showcase uses fictional dealers and a scripted writer because a real company needs a measured result
first (below), and the real-model scores of all 12 agents are still under the pass mark, so everything runs in testing mode.

## B. Real campaign in testing mode (free company discovery, real research)
1. Real dashboard, worker and scheduler running (http://127.0.0.1:8000), banner says Testing mode.
2. Same steps 3-6 as above. Companies come from **OpenStreetMap** (only businesses with a phone or website are kept; Dubai car dealers: about 70).
3. Messages go to your test phone only, 09:00-18:00 Mon-Fri Dubai, up to 10 a day.

**Why a real run stops at "no targets":** a company is only messaged after it has a measured result with evidence. For WhatsApp that
is the mystery-shop (how fast it really answers a buyer), which contacts real companies from a *second, dedicated SIM*, so it stays
held in testing mode. In a real trial (Sharjah) discovery, scoring, website research and reports all ran with the real model; the
campaign then ended with "no targets" for lack of that measurement. To close the gap: connect a mystery-shop SIM and say go for
mystery-shop only, or add a measured source that does not contact companies.

## If something looks stuck
- Home shows queued and failed jobs; failures are in plain English. The demo terminal logs each job.
- No messages on the phone: daily cap (10), your number not connected, or `OWNER_TEST_WHATSAPP` empty.
- Few companies (real run): OpenStreetMap lists fewer UAE businesses than Google.
