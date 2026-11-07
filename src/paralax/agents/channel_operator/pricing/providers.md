# Sending-capacity providers: price comparison

**Access date for every price: 8 Nov 2026.** Prices are USD unless stated, excluding tax. Re-check any row older than 30 days before a capacity proposal is approved (`capacity.prices_max_age_days`, CO-017). "Not verified" means the page did not show it; never fill it with a guess in a proposal.

Source ids refer to `playbook/SOURCES.md`.

## 1. Mailboxes and domains (what one sending inbox costs)

| Provider | Product | Mailbox price | Domain price | Minimum order | Warm-up / pre-warmed | Vendor sending advice | Lock-in / notes | Source |
|---|---|---|---|---|---|---|---|---|
| **Google Workspace** (base) | Direct Workspace user | Page served **INR** to our network: Base ₹99, Starter ₹270, Standard ₹1,080 per user/month (1-year commitment). **USD/AED price not verified.** | Bought separately (registrar) | 1 user | None; self-warm 14–21 days | Platform limits: 2,000 msgs/day, 3,000 external recipients/day, 500 on trial [S4] | We own everything | [S23], [S4] |
| **Microsoft 365** (base) | Business Basic | **$7.00**/user/month from 1 Jul 2026 ($6.00 before); no-Teams $5.40 | Registrar | 1 user | None; self-warm | Exchange Online: 10,000 recipients/day, 30 msgs/min; trial tenant 5,000 external/day [S8] | We own everything | [S24], [S8] |
| Microsoft 365 | Exchange Online (Plan 1) | $4.00/user/month, paid yearly | Registrar | 1 | None | As above | **Not verified** (search snippet only; page timed out) | [S24] |
| **Instantly** | Done-for-you Google account | **$5**/account/month | **$15**/domain/year | Not verified for DFY | Not pre-warmed | — | — | [S15] |
| Instantly | **Pre-warmed** Google account | **$10**/account/month | **$15**/domain/year | **Batches of 5** | Pre-warmed, SPF/DKIM/DMARC set | **Start 5/day, max 20–25/day** | **Instantly keeps domain ownership; no transfer** (conflict K9); needs an active Instantly plan after the 14-day trial | [S16] |
| Instantly | "Done-for-you / Airmail account" | $4/account/month | $15/year | Not verified | Not stated | — | Provider type not stated | [S15] |
| **Smartlead** (SmartSenders) | Fresh Google or Outlook (via Zapmail) | **$4.50**/mailbox/month | **$13**/domain/year | Not verified | Fresh: self-warm | — | — | [S17] |
| Smartlead | **Pre-warmed** Google or Outlook (via Zapmail) | **$9**/mailbox/month | **$18**/domain/year | Not verified | Pre-warmed | — | — | [S17] |
| Smartlead | Outlook via InfraInbox / SMTP via Mailreef | $5 / $3.99 per mailbox/month | $16 / $19 per year | Not verified | Fresh | — | — | [S17] |
| **Mailforge** | Shared-infrastructure mailbox | **$3**/slot/month ($75/mo for 25 monthly, $60/mo yearly) | **$14**/.com/year | **10 slots** (billed if unused) | Warm-up/pre-warm **not stated** | 30/mailbox/day (max 100); 2–3 mailboxes/domain | — | [S18] |
| **Infraforge** | Dedicated-infrastructure mailbox | **$4**/slot/month (25 slots: $83/mo yearly, $100/mo quarterly) | **$14**/.com/year | 10 slots | Pre-warmed product exists, **price not verified** | 30/day (max 100); 2–3/domain | Dedicated IP **$99**/IP/month | [S19] |
| **Primeforge** (Salesforge family; Google/Microsoft) | **Pre-warmed** mailbox | **$9**/month ($90/year) | **$18**/.com/year | **4 domains + 12 mailboxes** | Pre-warmed (duration varies); added mailboxes need ≥2 weeks warm-up | 2–3 mailboxes/domain (max 5) | — | [S20] |
| **Maildoso** | Mailbox (monthly plans) | **$75 for 30** ($2.50 each); $225/300; $499/1,000 | $15/year (FAQ) or $12/year (page; inconsistent) | Smallest plan 30 | New mailboxes/domains: **≥14 days** warm-up | **Cold email max 15/mailbox/day** | — | [S21] |
| Maildoso | **Pre-warmed domain** add-on | (mailboxes billed as above) | **$11.9**/domain/month (FAQ: $11.99) | 1 domain | Pre-warmed; launch day one | Up to 50 mailboxes and 750 emails/day per domain | — | [S21] |
| **Zapmail** | Google or Microsoft mailbox | Starter **$39/10** ($3.90), Growth $99/30, Pro $299/100 | **Not verified** | Smallest plan 10 | Fresh: vendor implies 3–4 weeks warm-up | **Not stated** | Workspace mailbox price rises after year 1 (rate not given) | [S22] |
| Zapmail | **Pre-warmed** mailbox | **"From $6"**/mailbox, domains included | Included | **Not verified** | Pre-warmed ("skip 3–4 weeks") | Not stated | Tiers and terms **not verified** | [S22] |

## 2. Sending platforms (only needed if we do not use our own Gmail/SMTP rotation)

Our adapter default is our own Gmail/SMTP sending with our own rotation and caps (PROJECT_CONTEXT §8); a platform is a plug-in, not a requirement.

| Platform | Plan | Price/month (monthly billing) | Annual | Emails/month | Contacts | Accounts and warm-up | Source |
|---|---|---|---|---|---|---|---|
| Instantly | Growth | $47 | ≈$37.60 (page) | 5,000 | 1,000 uploaded | Unlimited accounts and warm-up | [S15] |
| Instantly | Hypergrowth | $107 (a conflicting $358 bundle label appears) | ≈$85.58 | 125,000 | 25,000 | Unlimited | [S15] |
| Instantly | Light Speed | $358 | ≈$286.30 | 500,000 | 100,000 | Unlimited accounts; warm-up not explicit | [S15] |
| Smartlead | Base | $39 | $32 | 6,000 | 2,000 active | Unlimited accounts; warm-up per plan not stated | [S17] |
| Smartlead | Pro | $94 | $78 | 90,000 | 30,000 | Unlimited accounts | [S17] |
| Smartlead | Unlimited Smart / Prime | $174 / $379 | $144 / $315 | 150,000 / 500,000 | not stated | Unlimited accounts | [S17] |

Monthly email need at defaults: one domain × 25/day × ~22 working days ≈ 550 emails/month. Instantly Growth (5,000/month) covers about 9 domains; Smartlead Base (6,000/month) about 10.

## 3. Worked comparison (for the capacity-proposal template, CO-017)

Need: **+75 cold emails/day** → 3 domains × 25/day, 2 inboxes each = **6 inboxes**.

| Option | Monthly | Yearly domains | Day-1 capacity | Full capacity | Lead time | Lock-in | Price verified? |
|---|---|---|---|---|---|---|---|
| Zapmail pre-warmed | 6 × "from $6" = **≈$36** | included | 6 × 5 = 30/day | 75/day after ~1 week ramp | Day 1 | No | **No** (only a "from" price) |
| Smartlead SmartSenders pre-warmed (Zapmail) | 6 × $9 = **$54** | 3 × $18 = $54 | 30/day | 75/day after ~1 week | Day 1 | No | Yes |
| Instantly pre-warmed | 10 × $10 = **$100** (batches of 5) | 3 × $15 = $45 | 30/day (6 used) | 75/day; capped 20–25/inbox | Day 1 | **Yes, Instantly owns the domains** | Yes |
| Primeforge pre-warmed | 12 × $9 = **$108** (min 12) | 4 × $18 = $72 | 30/day (6 used) | 75/day | Day 1 | No | Yes |
| Mailforge fresh (self-warm) | 10 slots × $3 = **$30** (min 10) | 3 × $14 = $42 | 0 | 75/day after 21-day warm-up + ramp | ~4 weeks | No | Yes (warm-up inclusion not stated) |
| Microsoft 365 Business Basic, self-warm | 6 × $7 = **$42** | registrar (not priced here) | 0 | 75/day after warm-up + ramp | ~4 weeks | No | Yes |

How the agent reads this: the cheapest **verified** option that meets the date wins (here Smartlead/Zapmail pre-warmed at $54/month + $54/year if capacity is needed this week; Mailforge at $30/month + $42/year if 4 weeks is acceptable). The unverified Zapmail "from $6" is listed but cannot be the recommendation until a quote confirms it. Every proposal states that pre-warmed inboxes give about 40% of the target capacity on day one and the full amount after the ramp (CO-025, CO-027).

## 4. Not verified / to confirm before any purchase
- Google Workspace USD/AED price for a UAE billing account (page geolocated to INR).
- Exchange Online Plan 1 price (search snippet only).
- Zapmail pre-warmed tiers, minimums and domain price; Zapmail and Primeforge per-mailbox sending advice.
- Infraforge pre-warmed price; whether Mailforge/Infraforge include warm-up.
- Instantly done-for-you Microsoft accounts; annual account pricing.
- Maildoso domain price ($12 vs $15) and pre-warmed price ($11.9 vs $11.99).
- WhatsApp numbers (local UAE SIMs/eSIMs) and LinkedIn Premium/Sales Navigator seat prices were out of scope for this sprint; Sales Navigator InMail credits are in [S42].
