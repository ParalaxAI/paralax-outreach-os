# Owner decisions: 9 November 2026

Decided by Ronit (owner) after the Day 1 report. These override any conflicting playbook default; the hard guardrails listed at the end are unaffected.

## A. Approved operating decisions

| # | Decision | Where it lives |
|---|---|---|
| A1 | SQLite on the laptop until the server, then Postgres | `.env` `DATABASE_URL`; Alembic migrations run on both |
| A2 | UAE sending hours **Mon–Fri 09:00–18:00 Asia/Dubai**, provisional until legal review | `src/paralax/compliance/uae.py` (`UAE_RULES`) |
| A3 | HBR "Short Life of Online Sales Leads" figures are **banned from messages** (paywalled, not verified) | Copywriter playbook; Proxy Researcher and Report Builder playbooks |
| A4 | **No recording** in mystery-shopping; no named staff in findings | Proxy Researcher playbook (PR-031) |
| A5 | Role addresses (info@, sales@) are accepted as verified **only for company-level contacts** (`people.is_company_contact`), never for named people | Contact verification (Day 2 Market Mapper, Day 4 Contact Finder) |

## B. Risks accepted by owner, 2026-11-09

The research flagged four legal/platform-policy risks. The owner has read them and **accepts the risks**. The fully automated approach stays. Each one is a **per-campaign switch** (`campaigns.options`, dashboard → campaign → "Owner switches", admin only, every change logged as `campaign.options_changed`). All are **on by default** and can be turned off at any time without code changes. Agents can never propose changes to these switches (`campaign.` keys are locked in `services/decisions.py`).

| # | Risk (source of the flag) | Owner decision | Switch | Effect when switched off |
|---|---|---|---|---|
| B1 | **Cold WhatsApp first touch.** WhatsApp's Business Messaging Policy (updated 23 Sep 2026) expects the person's opt-in. The WhatsApp Business app terms restrict unapproved third-party apps; Unipile connects as a linked device. (Copywriter C6; Channel Operators K1/K2) | Cold WhatsApp stays a full first-touch channel via Unipile (Day 3), with account pools, rotation and adaptive volumes | `whatsapp_cold_first_touch` | First touch only to numbers the company publicly lists (`compliance:whatsapp_not_public_number`) |
| B2 | **LinkedIn automation.** The LinkedIn User Agreement (§8.2) bans automated invitations and messages. (Channel Operators K3) | Automated invitations and messages via Unipile stay as planned (Day 3) | `linkedin_automation` | Every LinkedIn send is blocked (`campaign_options:linkedin_automation_off`) |
| B3 | **Google review scraping.** Google's terms forbid scraping Maps; the Places API returns only 5 reviews per place. (Market Mapper, Qualifier research) | The Proxy Researcher uses the official Places API first, and review scraping (Apify/Outscraper) where 5 reviews aren't enough | `review_scraping` | The adapter registry refuses the scraper implementations; official API only |
| B4 | **Arabic without native review.** The Arabic phrase lists haven't been reviewed by a native Gulf Arabic speaker. (Copywriter) | The Copywriter may write and send Arabic automatically | `arabic_auto_send` | Arabic messages are blocked at the gate (`campaign_options:arabic_auto_send_off`) for a human to send |

## C. Hard guardrails: unchanged and locked, whatever the switches say

- An opt-out line in every message ("Reply STOP to opt out." / Arabic equivalent).
- STOP / do-not-contact respected immediately on every channel and account.
- Channel-health throttling, and automatic resting on bans, blocks and complaints.
- A pool-wide complaint spike pauses the channel for message review instead of adding accounts.
- A banned account's threads are never continued from another account.
- Platform-enforced limits (provider quotas, LinkedIn's own invite cap) are never exceeded.
- Evidence-only claims, target verification (fails closed), and the UAE allowed hours.

Guardrail tests: `tests/guardrails/test_campaign_options.py`, plus the WhatsApp cases in `tests/guardrails/test_send_gates.py`.
