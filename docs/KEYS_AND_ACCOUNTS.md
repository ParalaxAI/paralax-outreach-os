# Keys and accounts: what's missing and what waits on each

Updated: 9 Nov 2026 (end of Day 2). Put every key in `.env` yourself (never in chat). `uv run paralax safety-check` shows what is still missing.

Until these exist, everything runs on fakes and the local seed mailbox (`var/seed_mail/`). The full email loop (research → report → copy → approvals → send → replies/STOP) is tested end to end without them.

| # | Key / account | `.env` names | What waits on it |
|---|---|---|---|
| 1 | **OpenAI API key** | `OPENAI_API_KEY` (optional fallbacks: `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`) | Every agent's live run. **Qualification evals** (`paralax eval <agent>`) must pass with the real model before any live job; until then live jobs stop with "agent not qualified". This covers: industry selection and query building (Market Mapper), soft-intent judgement (Qualifier), review complaint themes (Proxy Researcher), the Copywriter's writing, humanizer and rewrite, and the LLM judge. |
| 2 | **Google Places API key** | `GOOGLE_PLACES_API_KEY` | The Market Mapper's company list (tiled UAE searches), and the Proxy Researcher's official rating, rating count and 5 official reviews. Billing note: phone/website/rating fields bill at the top Text Search tier (≈ USD 35 per 1,000 requests after 1,000 free a month). |
| 3 | **Review scraper** (Apify **or** Outscraper) | `APIFY_API_TOKEN` or `OUTSCRAPER_API_KEY` | Review metrics beyond Google's 5 reviews, including the **owner-response rate and owner-response delay** (the official API has no owner replies). Owner switch `review_scraping` (decision B3). |
| 4 | **Email verifier** (NeverBounce **or** ZeroBounce) | `NEVERBOUNCE_API_KEY` or `ZEROBOUNCE_API_KEY` | Verified email contacts. **Without it, no email can be sent**: the target-verification gate only allows verified contacts (locked). |
| 5 | **Pre-warmed inboxes + sending domains** | Per inbox, registered in the dashboard: SMTP/IMAP host, port, username; the password goes in `.env` under the name stored on the account (e.g. `INBOX_1_SMTP_PASSWORD`). DNS: SPF, DKIM, DMARC. | Real email sending and reading real replies (IMAP inbox polling). The safety check stays FAIL until at least one real account exists, its domain passes SPF/DKIM/DMARC, and it is pre-warmed. I can compare providers and post a Gate 4 cost proposal: the Channel Operators research has a pricing table in `src/paralax/agents/channel_operator/pricing/providers.md`. |
| 6 | **Alert Gmail app password** | `ALERT_GMAIL_USER`, `ALERT_GMAIL_APP_PASSWORD`, `ALERT_RECIPIENTS` | Critical alerts by email (worker down, account banned/suspended/at risk, sending paused, stale version). Until then alerts appear only on the dashboard. The safety check stays FAIL. |
| 7 | **Unipile + WhatsApp numbers + LinkedIn accounts** | `UNIPILE_DSN`, `UNIPILE_API_KEY`; numbers/accounts connected in Unipile (no trial reuse); **the one LinkedIn account connected as Sales Navigator** (so search and InMail are available; owner decision F2) | **Day 3:** WhatsApp and LinkedIn sending and inbound chat (cold WhatsApp first touch and LinkedIn automation per owner switches B1/B2). **Day 6:** the WhatsApp mystery-shop proxy. **Stop the DubiCars agent first** (it shares the Unipile account and Ronit's number); its chats are recorded as foreign and never adopted. |

Later in the week (the owner provides each before its day; a reminder goes out at the end of the day before, decision G4):

| Needed by | Item | What waits on it |
|---|---|---|
| Day 5 | Cal.com or Calendly booking link | The right-hook booking link and meeting reminders |
| Day 6 | Google Sheet link shared (Editor) with the service account; `GOOGLE_SERVICE_ACCOUNT_FILE` | The Sheets export (leads, findings, verdicts) |
| Day 7 | VPS (Hetzner / DigitalOcean) + SSH, and a domain or subdomain for HTTPS | Running 24/7 on the server, plus Postgres |
| Any time | Docker Desktop on the laptop (optional) | Postgres locally; until then SQLite (approved) |

## Order of operations once keys arrive

1. Add the keys to `.env`.
2. Run `uv run paralax eval <agent>` for market_mapper, qualifier, proxy_researcher, report_builder and copywriter, until they pass with the real model.
3. Register the inboxes; check that the DNS flags pass.
4. `uv run paralax safety-check` → all PASS.
5. **Half-day safety check**, Part B (`docs/safety/SAFETY_CHECK.md`), red-teaming against our own inboxes, then sign-off.
6. Only then: the first approved batch to real prospects.
