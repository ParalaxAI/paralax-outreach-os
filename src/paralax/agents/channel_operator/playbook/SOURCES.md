# Channel Operators knowledge base: sources

Access date for every web source below: **8 Nov 2026**.

How to read the status field:
- **primary read**: the platform's, standard body's or vendor's own page was opened and the cited points were read in it.
- **partial**: an official page was opened but did not contain every point we wanted, or was inconsistent; the gap is named.
- **secondary**: only press coverage, law-firm commentary, search-result summaries or third-party blogs were read. Numbers from these are marked "unverified (secondary)" here and in the playbook. They may inform a default; they may never be presented to a human as a platform rule.

Rules followed: no quote longer than about 15 words; every number below comes from a page that was opened, with its URL; anything else is labelled unverified. Vendor pages (S15 to S24, S33 to S36) describe the vendor's own product and are commercial sources: their "recommended" limits are vendor advice, not platform limits.

Pricing note: prices change often. Every price in `pricing/providers.md` carries this access date and must be re-checked before a cost proposal is approved (CO-017).

---

## A. Email: mailbox-provider requirements

### [S1] Google, "Email sender guidelines" (Google Workspace Admin Help)
- URL: https://support.google.com/a/answer/81126 (no last-updated date on the page)
- Taken from it:
  - Applies to mail sent to personal Gmail accounts (@gmail.com, @googlemail.com). Requirements for all senders in force since 1 Feb 2024.
  - All senders: SPF **or** DKIM; valid forward and reverse DNS (PTR); TLS; spam rate in Postmaster Tools below **0.3%**; RFC 5322 formatting; do not impersonate Gmail From headers.
  - Bulk senders (more than 5,000 messages a day; the heading says "5,000 or more"): SPF **and** DKIM, DMARC (policy may be `none`), From domain aligned with SPF or DKIM, one-click unsubscribe plus a visible unsubscribe link for marketing and subscribed messages.
  - Monitoring: keep spam rate below **0.10%** and avoid ever reaching **0.30%**.
  - DKIM key at least 1024 bits; 2048 recommended.
  - Headers, display names and subjects must be accurate; do not use "Re:" or "Fwd:" unless the message really is a reply or forward; do not hide content.
  - Ramp volume gradually; how fast depends on volume, frequency and recipient feedback. Send at a steady rate, not in bursts; suddenly doubling volume without history can trigger rate limiting.
  - Rate limiting: Gmail typically answers with **4.7.28** when a quota is exceeded; pause at least **10 minutes**, then resume on one connection and add connections one at a time.
  - Do not buy addresses; make sure recipients opted in.
- Use: CO-022, CO-023, CO-027, CO-028, CO-031, CO-032, CO-033, CO-034.
- Status: **primary read**. Note: the page's opt-in advice is written for subscription mail; it conflicts in spirit with cold B2B email (see PLAYBOOK §9, conflict K6).

### [S2] Google, "Email sender guidelines FAQ"
- URL: https://support.google.com/a/answer/14229414
- Taken from it:
  - Bulk sender: close to 5,000 or more messages to personal Gmail accounts in 24 hours; messages from the **same primary domain count together**; bulk status is **permanent** once assigned.
  - Spam rate is calculated daily from user reports; keep it below 0.1% and never reach 0.3%. At 0.3% or more a bulk sender is **ineligible for mitigation** (from June 2024) and becomes eligible again after **7 consecutive days** below 0.3%.
  - Feb 2024: requirements started. **Nov 2025**: Gmail ramped up enforcement, including temporary and permanent rejections. New domains follow an accelerated enforcement timetable.
  - One-click unsubscribe applies to marketing and promotional mail (not transactional), implemented with List-Unsubscribe headers per RFC 8058; mailto or body-only links do not meet it. Google recommends honouring unsubscribes within **48 hours**.
- Use: CO-023, CO-032, CO-039.
- Status: **primary read**.

### [S3] Google, "Set up Postmaster Tools" (Gmail Help)
- URL: https://support.google.com/a/answer/9981691
- Taken from it: dashboards cover spam rate, reputation, authentication and delivery errors for mail to personal Gmail accounts; the domain must be verified; data can be **missing when daily volume is too low** (privacy protection). No numeric minimum is given.
- Use: CO-009, CO-038 (why rates are not observable at our per-domain volumes).
- Status: **primary read** (no minimum volume published).

### [S4] Google Workspace, "Gmail sending limits in Google Workspace"
- URL: https://knowledge.workspace.google.com/admin/gmail/gmail-sending-limits-in-google-workspace (redirected from support.google.com/a/answer/166852)
- Taken from it: per user per rolling 24 h: **2,000** messages (1,500 mail merge; **500** for trial accounts); 10,000 total recipients; **3,000 external recipients**; 3,000 unique recipients of which 2,000 external. Trial limits rise only after the domain has paid at least USD 100 cumulatively, which can take up to 75 days. Exceeding a limit blocks sending for **up to 24 hours**; repeated violations can suspend the account; spam sending can restrict it permanently. Limits can change without notice.
- Use: CO-001, CO-037, testset co-tc-008.
- Status: **primary read**.

### [S5] Yahoo, "Sender Best Practices" (Yahoo Sender Hub)
- URL: https://senders.yahooinc.com/best-practices/
- Taken from it: all senders: SPF or DKIM, complaint rate below **0.3%**, valid forward and reverse DNS, RFC 5321/5322. Bulk senders: SPF **and** DKIM, DMARC at least `p=none` that passes, relaxed alignment acceptable; List-Unsubscribe supporting one-click (RFC 8058 POST highly recommended, mailto acceptable), a visible unsubscribe link, honour unsubscribes within **2 days**; complaint rate below 0.3% (measured on inbox-delivered mail). Recommendations: DKIM ≥ 1024 bits, enrol in the Complaint Feedback Loop, remove invalid recipients promptly. Yahoo may close a connection at its per-connection limit without an error; reconnecting immediately is allowed. No volume threshold for "bulk" is published.
- Use: CO-022, CO-023, CO-032, CO-038.
- Status: **primary read**.

### [S6] Yahoo, "Complaint Feedback Loop"
- URL: https://senders.yahooinc.com/complaint-feedback-loop/
- Taken from it: Yahoo sends an ARF report when a recipient marks mail as spam; DKIM-signed mail only, enrolled per domain; senders should **suppress the complaining recipient**.
- Use: CO-031, CO-038.
- Status: **primary read**.

### [S7] Microsoft Defender for Office 365 blog, "Strengthening Email Ecosystem: Outlook's New Requirements for High-Volume Senders"
- URL: https://techcommunity.microsoft.com/blog/microsoftdefenderforoffice365blog/strengthening-email-ecosystem-outlook%E2%80%99s-new-requirements-for-high%E2%80%90volume-senders/4399730 (published 2 Apr 2025, v4.0 updated 30 Apr 2025)
- Taken from it: applies to domains sending more than **5,000 emails a day** to Outlook.com consumer domains (hotmail.com, live.com, outlook.com). SPF pass, DKIM pass, DMARC at least `p=none` aligned with SPF or DKIM. Enforcement from **5 May 2025**. The rejection error is **550 5.7.515**. Safe Senders lists do not bypass enforcement. Recommended: valid From/Reply-To that can receive replies, a working unsubscribe link, remove invalid addresses, accurate subjects, send only to consenting recipients.
- Use: CO-022, CO-034.
- Status: **partial**: the post is internally inconsistent: one passage says non-compliant mail goes to Junk after 5 May 2025 with rejection "at a later date", another ties 550 5.7.515 rejection to 5 May. We treat both junking and rejection as possible.

### [S8] Microsoft Learn, "Exchange Online limits"
- URL: https://learn.microsoft.com/en-us/office365/servicedescriptions/exchange-online-service-description/exchange-online-limits (page dated 19 Oct 2026)
- Taken from it: recipient rate limit **10,000 recipients per day** per mailbox; message rate limit **30 messages per minute**; a tenant external recipient rate limit (TERRL) that depends on licence count, capped at **5,000 external recipients per day for trial tenants**; mail from default **onmicrosoft.com** domains is limited to **100 external recipients per organisation per 24 h**, with NDR **550 5.7.236**. Microsoft says Exchange Online is not suited to bulk mailing.
- Use: CO-001, CO-037.
- Status: **primary read**.

### [S9] RFC 8058, "Signaling One-Click Functionality for List Email Headers"
- URL: https://www.rfc-editor.org/rfc/rfc8058 (J. Levine, T. Herkula, January 2017, Proposed Standard)
- Taken from it: a `List-Unsubscribe` header with one HTTPS URI (mailto may also appear) plus `List-Unsubscribe-Post: List-Unsubscribe=One-Click`; a DKIM signature that covers both headers; the URI must encode the recipient and list with an opaque, hard-to-forge token; the POST endpoint must not redirect and needs no cookies or authorisation. Receivers must not offer one-click for messages without the DKIM coverage.
- Use: CO-023.
- Status: **primary read**.

### [S10] RFC 2369, "The Use of URLs as Meta-Syntax for Core Mail List Commands and their Transport through Message Header Fields"
- URL: https://www.rfc-editor.org/rfc/rfc2369 (G. Neufeld, J. Baer, July 1998, Proposed Standard)
- Taken from it: `List-Unsubscribe` carries one or more angle-bracketed URLs (mailto preferred, http allowed) in order of preference; clients use the leftmost one they support. Each List- field at most once per message.
- Use: CO-023.
- Status: **primary read**.

### [S11] M3AAWG, "Sender Best Common Practices", Version 3.0, February 2015
- URL: https://www.m3aawg.org/sites/default/files/document/M3AAWG_Senders_BCP_Ver3-2015-02.pdf (PDF text extracted and read)
- Taken from it:
  - Unsubscribe: make it easy; process requests without delay; the longer removal takes, the more likely recipients complain; support List-Unsubscribe.
  - Volume: consistency of volume plays an integral part in IP reputation and deliverability, especially to free mailbox providers; ESPs should warm new IPs with a defined process.
  - Bounces: about **95%** of returns are synchronous; 4xx = temporary (re-queue and retry; some receivers tempfail on purpose to test RFC compliance), 5xx = permanent (do not retry); "user unknown" must be suppressed; large volumes of hard bounces hurt reputation. Remove an address that bounces **consecutively at least two times over two weeks or more**.
  - Feedback loops: handle FBL and direct complaints; complaints are a key reputation input.
  - The end user's expectations are the highest priority, whatever is legally allowed.
- Use: CO-007, CO-015, CO-023, CO-029, CO-031, CO-033.
- Status: **primary read** (pp. 5–6, 11–13, 14). Dated (2015) but still the industry baseline.

### [S12] Spamhaus, "Domain Blocklist (DBL) FAQ"
- URL: https://www.spamhaus.org/faqs/domain-blocklist/
- Taken from it: the DBL lists domains with poor reputation (spam, phishing, malware, botnet C&C); most listings are automatic; **unknown domains start with a poor reputation by default** until they build one through legitimate use. **Snowshoe** spamming spreads mail across many frequently changing domains and IPs; legitimate senders use far fewer, durable domains. Check via check.spamhaus.org or a DNS query under `dbl.spamhaus.org` (127.0.1.x = listed; do not automate queries against the website). Listings expire automatically when the activity stops; removal requests are free (anyone charging is a scam); approved removals propagate within about 24 hours. Spamhaus's guidance for bulk mail is confirmed opt-in only.
- Use: CO-035, CO-039, IR-2.
- Status: **primary read**. The separate Zero Reputation Domain product page returned 404, so no ZRD listing duration is cited.

### [S13] WIPO, "Guide to WIPO Domain Name Dispute Resolution" (UDRP)
- URL: https://www.wipo.int/amc/en/domains/guide/
- Taken from it: a complainant must show the domain is identical or confusingly similar to its mark, the registrant has no rights or legitimate interest, and it was registered and used in bad faith; bad-faith examples include registering mainly to disrupt a competitor or to attract users by creating confusion with someone else's mark.
- Use: CO-021.
- Status: **primary read**.

### [S14] GlockApps, "Inbox Email Tester"
- URL: https://glockapps.com/inbox-email-tester/
- Taken from it: an inbox-placement test sends a real message to the tool's test addresses and reports per mailbox provider whether it landed in Inbox, a Tab, Spam or went Missing; the first two full tests are free. The page does not name the providers or describe the seed list.
- Use: CO-036 (seed-list placement testing as a method).
- Status: **partial** (method confirmed; providers, seed composition and pricing not read).

---

## B. Email: sending platforms and inbox providers (pricing and vendor advice)

### [S15] Instantly, pricing pages
- URLs: https://instantly.ai/pricing and https://instantly.ai/pricing.md
- Taken from it: Outreach plans Growth **$47/mo** (5,000 emails/mo, 1,000 uploaded contacts), Hypergrowth **$107/mo** (125,000 / 25,000), Light Speed **$358/mo** (500,000 / 100,000), unlimited email accounts and warm-up on Growth and Hypergrowth; annual prices about 20% lower on the HTML page. Accounts: **pre-warmed Google account $10/mo**, done-for-you Google account **$5/mo**, "done-for-you / Airmail account" $4/mo, domain **$15/yr**.
- Use: pricing/providers.md, CO-017.
- Status: **partial**: the HTML page also shows a "Hypergrowth" bundle at $358 that conflicts with $107; the .md page lists no annual prices.

### [S16] Instantly Help Center, "Pre-warmed accounts"
- URL: https://help.instantly.ai/en/articles/9969215-pre-warmed-accounts
- Taken from it: warm-up already done, SPF/DKIM/DMARC preconfigured; $15 per domain per year, $10 per account per month; sold **only in batches of 5**; **start at 5 emails a day per account and increase gradually; recommended maximum 20–25 a day**; needs an active Outbound plan after the 14-day trial; Google only; **Instantly keeps domain ownership and admin access; domains cannot be transferred**.
- Use: CO-025, CO-026, CO-017, pricing.
- Status: **primary read**.

### [S17] Smartlead, pricing page
- URL: https://www.smartlead.ai/pricing
- Taken from it: Base **$39/mo** (2,000 active contacts, 6,000 emails/mo), Pro **$94/mo** (30,000 / 90,000), Unlimited Smart $174/mo (150,000 emails), Unlimited Prime $379/mo (500,000); annual saves 17%; unlimited email accounts on all plans. SmartSenders mailboxes: fresh Google or Outlook via Zapmail $4.50/mailbox/mo + $13/domain/yr; **pre-warmed Google or Outlook (Zapmail) $9/mailbox/mo + $18/domain/yr**; Outlook via InfraInbox $5 + $16/yr; SMTP (Mailreef) $3.99 + $19/yr.
- Use: pricing, CO-017.
- Status: **partial**: a summary block shows $59 for every plan, conflicting with the plan cards (we used the cards); per-plan warm-up inclusion is not stated.

### [S18] Mailforge, pricing page
- URL: https://www.mailforge.ai/pricing
- Taken from it: **$3 per mailbox slot per month** (25 slots: $75/mo monthly, $60/mo yearly); **minimum 10 slots**; slots billed whether used or not; .com domain **$14/yr**; vendor recommends **30 emails per mailbox per day (max 100)** and **2–3 mailboxes per domain**. Warm-up or pre-warming is not stated.
- Use: CO-026, pricing.
- Status: **primary read** (pre-warm and warm-up inclusion not stated).

### [S19] Infraforge, pricing page
- URL: https://www.infraforge.ai/pricing
- Taken from it: **$4 per mailbox slot per month** (25 slots: $83/mo yearly, $100/mo quarterly); minimum 10 slots; domain $14/yr; **dedicated IP $99/IP/mo**; same 30/day (max 100) and 2–3 mailboxes per domain advice; a pre-warmed product is linked but unpriced.
- Use: pricing.
- Status: **partial** (pre-warmed price not shown; the pre-warmed domains URL returned 404).

### [S20] Salesforge Help Center, "Pre-warmed mailboxes on Primeforge"
- URL: https://help.salesforge.ai/en/articles/10333621-pre-warmed-mailboxes-on-primeforge
- Taken from it: Primeforge (the Salesforge family's Google/Microsoft product) pre-warmed mailbox **$9/mo** ($4.50 slot + $4.50 pre-warming; $90/yr; small volume discounts), domain **$18/yr**, **minimum 4 domains with 12 mailboxes**; warm-up duration varies with inventory; mailboxes added later are not pre-warmed and need **at least two weeks** of warm-up; changing the username needs one to two weeks of new warm-up; up to 5 mailboxes per domain, 2–3 recommended.
- Use: CO-024, CO-025, pricing.
- Status: **primary read**.

### [S21] Maildoso, pricing page
- URL: https://maildoso.ai/pricing (redirected from maildoso.com)
- Taken from it: monthly mailbox plans 30 for $75 ($2.50 each), 300 for $225, 1,000 for $499; legacy quarterly plans include domains; **pre-warmed domain add-on $11.9/mo** (FAQ says $11.99) for up to 50 mailboxes and up to 750 emails/day per domain; domains $15/yr (FAQ) or $12/yr (elsewhere on the page); new mailboxes and domains need **at least 14 days** of warm-up; **cold email capped at 15 emails per mailbox per day** on every plan.
- Use: CO-024, CO-026, pricing.
- Status: **partial** (two internal price inconsistencies noted).

### [S22] Zapmail, pricing page
- URL: https://zapmail.ai/pricing
- Taken from it: Google or Microsoft mailboxes: Starter **$39/mo for 10** ($3.90 each), Growth $99/30, Pro $299/100; "from $2.50" headline not matched by any plan; Google Workspace mailbox price rises after the first year (new rate not given); **pre-warmed plans include domains and start from $6 per mailbox**, and "skip 3 to 4 weeks of warmup"; ZapShield blocklist monitoring $3/domain/mo. Domain price and sending limits not stated.
- Use: CO-024, pricing.
- Status: **partial** (pre-warmed tiers, domain price, limits not shown).

### [S23] Google Workspace, pricing page
- URLs: https://workspace.google.com/pricing and https://workspace.google.com/intl/en_ae/pricing.html
- Taken from it: both URLs served **India-localised prices in INR** to our network: Base ₹99, Starter ₹270, Standard ₹1,080 per user per month on a one-year commitment (excl. tax). No sending limits on the pricing page (see S4).
- Use: pricing (base option).
- Status: **partial**: USD or AED prices for a UAE billing account were **not verified**.

### [S24] Microsoft, "Microsoft 365 pricing and packaging updates" (2026)
- URL: https://www.microsoft.com/en-us/licensing/news/2026-m365-packaging-pricing-updates
- Taken from it: from **1 Jul 2026**, Microsoft 365 Business Basic with Teams **$6.00 → $7.00**, without Teams $4.40 → $5.40; Business Standard $12.50 → $14.00 (USD per user per month, commercial).
- Also: a search-result summary of microsoft.com plan pages gave Exchange Online (Plan 1) at $4.00 per user per month paid yearly; that page timed out and was not read.
- Use: pricing (base option).
- Status: **primary read** for Business Basic/Standard; **secondary** for Exchange Online Plan 1.

---

## C. WhatsApp

### [S25] WhatsApp Business Messaging Policy (updated 23 Sep 2026)
- URL: https://whatsappbusiness.com/hi/policy/ (redirected from business.whatsapp.com/policy; Hindi-locale page, date shown as 23 September 2026)
- Taken from it:
  - Applies to the WhatsApp Business app, the Business Platform and other business offerings.
  - You may contact someone only if they gave you their number **and** you received their opt-in permission to be contacted; both are required.
  - Respect requests to block, stop or opt out, on WhatsApp or elsewhere, including removing them from your contact list. Do not mislead, deceive or spam.
  - Blocks and reports can be used to **limit how many people a business can message**; very poor feedback or violations lead to restrictions; severe or repeated violations lead to a ban, which can restrict future use of other WhatsApp business products.
  - Unauthorised large-scale messaging is grounds to limit or remove access.
  - Platform: business-initiated conversations only with approved templates; free-form replies within a **24-hour customer service window** that resets with each user message.
  - Enforcement uses automated tools and human review; appeals go through the Business Help Center.
- Use: CO-040, CO-042, CO-047, CO-048, CO-049; conflict K1.
- Status: **primary read**.

### [S26] WhatsApp, "Terms for WhatsApp Business App" (effective 23 Sep 2026)
- URL: https://www.whatsapp.com/legal/WhatsApp-Terms-for-WhatsApp-Business-App
- Taken from it: businesses must get the consents needed before messaging people (opt-in given as an example) and honour stop/opt-out requests; no spam or unsolicited communications; no apps that interact with the services **without WhatsApp's prior written consent**; multi-device use limited to tools WhatsApp provides; WhatsApp may limit, throttle, suspend or terminate accounts, including for excessive negative feedback; after termination a business may not open a new business account without written permission.
- Use: CO-048, CO-058; conflict K2 (Unipile).
- Status: **primary read**.

### [S27] Meta for Developers, "Messaging limits" (WhatsApp Business Platform)
- URL: https://developers.facebook.com/docs/whatsapp/messaging-limits
- Taken from it: the limit is the number of **unique users messaged outside a customer service window in a moving 24 h**, set at the **business portfolio** level and shared by all its numbers. Tiers: **250** (new), **2,000** after a scaling path (business verification, or 2,000 delivered template messages to unique users in 30 days with high quality), then **10,000, 100,000, unlimited** by automatic scaling within 6 hours when quality is high and at least half the current limit was used in the last 7 days.
- Use: CO-049.
- Status: **primary read** (the quality-rating page linked from older docs returned 404).

### [S28] Meta for Developers, "Send messages", section "Message quality"
- URL: https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages
- Taken from it: quality is scored from how users received your messages over the **past seven days, weighted by recency**, using **blocks, reports, mutes, archives** and block reasons; guidance: message only opted-in users, personalise, avoid open-ended introductory messages, do not send too many per day; quality can change within minutes on high-traffic numbers.
- Use: CO-047.
- Status: **primary read** (green/yellow/red statuses and thresholds not on this page).

### [S29] WhatsApp Help Center, "About restricted accounts"
- URL: https://faq.whatsapp.com/717472490411581/?cms_platform=web
- Taken from it: notices "Your account is currently restricted" / "may be restricted soon"; caused by spam, automated or bulk messages; while restricted you **cannot start chats with new contacts**, create groups or use linked devices, but can keep chatting with existing contacts; lifts automatically after a set time (duration not published; shown in-app).
- Use: CO-046, IR-4.
- Status: **primary read**.

### [S30] WhatsApp Help Center, "Unauthorized use of automated or bulk messaging on WhatsApp"
- URL: https://faq.whatsapp.com/5957850900902049
- Taken from it: the apps are not designed for automated or bulk messaging, which violates the Terms; machine-learning classifiers detect and ban such accounts; WhatsApp has taken legal action since 7 Dec 2019 against misuse, including based on off-platform evidence such as companies' public claims.
- Use: CO-048; conflict K2.
- Status: **primary read**.

### [S31] WhatsApp Help Center, "About account bans"
- URL: https://faq.whatsapp.com/465883178708358 (Hindi-locale page)
- Taken from it: bans follow Terms violations such as spam or scams; most reviews finish within 24 hours; **only one appeal is reviewed per number**; if no review option appears the ban is permanent; third parties cannot ban or unban.
- Use: CO-058, IR-1.
- Status: **primary read** (visible portion only).

### [S32] Press coverage: WhatsApp cap on messages to people who do not reply (Oct 2025)
- URLs (search results read, articles not opened): https://techcrunch.com/2025/10/17/whatsapp-will-curb-the-number-of-messages-people-and-businesses-can-send-without-a-response ; https://www.engadget.com/social-media/whatsapp-will-test-a-monthly-cap-on-messages-ignored-by-recipients-164024928.html ; https://gulfnews.com/technology/new-whatsapp-limits-could-block-messages-to-people-who-dont-reply-1.500312721
- Taken from it: WhatsApp announced a test of a monthly cap on messages sent to people who have not replied, counting messages from individuals and businesses; a reply removes them from the count; warnings shown near the limit; **no number published**.
- Use: CO-047.
- Status: **secondary** (no official Meta page found; rollout status unverified).

### [S33] Unipile, "WhatsApp" authentication docs
- URL: https://developer.unipile.com/docs/whatsapp
- Taken from it: an account connects by the user scanning a **QR code** or entering a pairing code in the WhatsApp app; status via polling or webhook. No limits or ban guidance on this page.
- Use: CO-043; conflict K2.
- Status: **primary read**.

### [S34] Unipile, "Provider limits and restrictions"
- URL: https://developer.unipile.com/docs/provider-limits-and-restrictions
- Taken from it:
  - WhatsApp: avoid brand-new accounts; warm new accounts with a few real conversations over several days; **fresh accounts can be blocked after only 2–3 new chats**; wait **up to 24 h after connecting or reconnecting** before outreach; keep new-chat creation low; first messages should invite replies; **at least 10–20 seconds between messages**; no numeric new-chat cap.
  - LinkedIn: invitations for paid active accounts **80–100/day and about 200/week**; free accounts about **150/week without a note** and about **5/month with a note**; limit hit returns **422 `cannot_resend_yet`** (only at the final step); profile retrieval about **100/day** (recommendation); free InMails to open profiles about 800/month cap, recommended 30–50/day; other routes default 100 actions/day; 429/500 on excess; random spacing across working-hours sessions; new or inactive accounts start low; accounts with **fewer than ~150 connections** may have invitation delivery issues; real accounts only.
  - Email: Gmail recommended 50–100/day; Workspace 100–150/day (up to 300); new accounts start at 20–50/day; Outlook daily 5,000 recipients, 1,000 non-relationship recipients.
- Use: CO-043, CO-044, CO-045, CO-051, CO-052, CO-053, CO-057.
- Status: **primary read** (vendor advice, not LinkedIn or WhatsApp statements).

---

## D. LinkedIn

### [S35] Unipile, "LinkedIn" authentication docs
- URL: https://developer.unipile.com/docs/linkedin
- Taken from it: connect with credentials or the `li_at` cookie (pass the same browser user agent to avoid disconnection); LinkedIn checkpoints (2FA, OTP, in-app validation, CAPTCHA, phone registration) must be solved by the user; optional proxy or country/IP selection; "infinite login" requires storing credentials and the TOTP secret securely.
- Use: CO-057 (CAPTCHAs go to the human; secrets in `.env`/secrets store only).
- Status: **primary read**.

### [S36] Unipile, "Invite users" docs
- URL: https://developer.unipile.com/docs/invite-users
- Taken from it: `POST /api/v1/users/invite` with `account_id`, `provider_id` (from `GET /api/v1/users/{public_identifier}`) and `message`; LinkedIn restricts invitations from accounts with low connection history or engagement.
- Use: CO-051, CO-052.
- Status: **primary read**.

### [S37] LinkedIn User Agreement (effective 3 Nov 2025)
- URL: https://www.linkedin.com/legal/user-agreement
- Taken from it: §8.2: do not use bots or other unauthorised automated methods to access the Services, add or download contacts, or send or redirect messages; do not build or use software or plug-ins that scrape; do not bypass security features or usage limits; §2.1: one account, in your real name; no false identity.
- Use: CO-057; conflict K3.
- Status: **primary read**.

### [S38] LinkedIn Help, "Automated activity on LinkedIn"
- URL: https://www.linkedin.com/help/linkedin/answer/a1340567
- Taken from it: third-party software or extensions that scrape, change the site or **automate activity** are not allowed; accounts can be restricted for automated activity; disable the tool and the account is re-enabled at the time in the notice.
- Use: CO-055, CO-057.
- Status: **primary read**.

### [S39] LinkedIn Help, "Invitation limit reached"
- URL: https://www.linkedin.com/help/linkedin/answer/a550555
- Taken from it: all members (Basic and Premium) are subject to invitation limits; **no number is published**; a restriction **typically lasts one week**; while restricted you cannot send or buy invitations and support cannot shorten it; withdrawing pending invitations does not lift it; Basic members can personalise **five** requests a month, Premium unlimited.
- Use: CO-051, CO-055.
- Status: **primary read**.

### [S40] LinkedIn Help, "Types of restrictions for sending invitations"
- URL: https://www.linkedin.com/help/linkedin/answer/a551012
- Taken from it: three triggers: (1) many invitations in a short time: wait a few hours, or **a few days** after several restrictions in a day; (2) **too many outstanding invitations** (ignored, pending or marked as spam): wait **up to one month**; (3) suspected automation: suspension or restriction, repeated suspensions can become **permanent**. Most restrictions lift within a week. After withdrawing an invitation you cannot re-invite that person for **up to three weeks**. Network cap 30,000 connections.
- Use: CO-053, CO-055, IR-5.
- Status: **primary read**.

### [S41] LinkedIn Help, "Personalize invitations to connect"
- URL: https://www.linkedin.com/help/linkedin/answer/a563153
- Taken from it: a personalised note is up to **200 characters**; free members can personalise **3** requests a month; Premium unlimited, but request limits still apply.
- Use: CO-054.
- Status: **primary read**. Conflicts with S39 (5 a month): recorded as conflict K8.

### [S42] LinkedIn Sales Navigator Help, "InMail message credits and renewal process"
- URL: https://www.linkedin.com/help/sales-navigator/answer/a543695
- Taken from it: Sales Navigator Core **50 InMail credits a month**, renewed on the 1st; maximum **150** held; an InMail accepted, declined or answered within **90 days** is credited back; **you cannot send another InMail to a member until they respond** to the previous one; no unlimited plan.
- Use: CO-056.
- Status: **primary read** (Advanced plan credits not on the page).

### [S43] Overloop, "LinkedIn outreach: limits and safety, 2026" (blog, 8 Jul 2026)
- URL: https://overloop.com/blog/linkedin-limits
- Taken from it: LinkedIn publishes no weekly number; community-reported ceiling about **100 invitations a week on a rolling 7 days**; suggested 10–25 invites a day in micro-batches with 30–120 seconds between invites; restriction ladder: warning banner, verification challenge, temporary send restriction (commonly 24–72 h), feature lockout, review or suspension; automation signals include identical copy at scale, very short gaps, multi-device logins and location changes.
- Use: CO-052, CO-055 (as unverified defaults only).
- Status: **secondary** (third-party blog; numbers unverified).

---

## E. UAE

### [S44] TDRA (then TRA) Unsolicited Electronic Communications ("Spam") policy, via Al Tamimi & Company
- URL: https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-electronic-marketing-consent-regime-for-the-uae (N. Schoorl, Al Tamimi & Co., 1 Oct 2010; redirected from mondaq.com)
- Taken from it: the policy (announced July 2010, with a Mobile Spam Annex) covers electronic communications with a **UAE link** (originating in the UAE, from a UAE company, accessed on a UAE device, or received by someone in the UAE); "spam" is **electronic marketing sent without consent**; all forms of consent are acceptable if clear, transparent and storable; opt-in is the default; the policy binds licensed telecom operators directly, who can block known spam sources; businesses are affected indirectly.
- Use: CO-006; conflict K5.
- Status: **secondary** (law-firm commentary; the TDRA text itself was not found on tdra.gov.ae).

### [S45] TDRA instruments named in search summaries
- URLs (search results only): https://www.DataGuidance.com/opinion/uae-overview-direct-marketing-requirements ; https://turtl.tamimi.com/story/law-update-issue-348-tmt/page/13
- Taken from it: an Unsolicited Electronic Communications Regulatory Policy v1.0 (30 Dec 2009), a Mobile Spam Policy v1.0 (29 Mar 2020) and a Mobile Marketing SMS Regulatory Policy (Resolution No. 17 of 2022).
- Use: CO-006 (context only).
- Status: **secondary** (unverified).

### [S46] UAE VoIP restriction on WhatsApp calls
- URLs: https://www.khaleejtimes.com/uae/whatsapp-voice-video-calls-in-uae-tra-issues-statement (22 Jun 2017, read); Gulf News "WhatsApp calls unblocked in UAE? TRA responds" (search result only)
- Taken from it: the TRA said there was no change to the UAE VoIP policy and that VoIP remains a prerogative of licensed providers; the statement does not restrict WhatsApp messaging. Current (2026) status of WhatsApp calling comes only from travel blogs.
- Use: CO-050.
- Status: **secondary** for the 2026 position (the 2017 statement was read).

---

## F. Internal sources

### [S47] Paralax internal documents
- `docs/SOP-V3-snapshot.txt` agent 10 playbooks (email: lookalike domains, 2–3 inboxes per domain, 2–3 weeks warm-up, ≥90% placement before first send, at most 30 cold emails per inbox per day, plain text, no pixel; health bounce <2%, complaints <0.1%, placement >90%; WhatsApp: team numbers, one-week warm-up, 20–30 new chats per number per day, never broadcast; LinkedIn: up to 20 requests a day, message after accept, acceptance >30%; example send windows Mon–Fri 10:00–12:00 / 16:00–18:00, avoid Friday 12:00–14:30); agent 6 (daily volume per sender is in the channel plan).
- `docs/PROJECT_CONTEXT.md` decisions #12–15, guardrails §3.6, §3.7, §3.10, §3.12, §3a, §3b, §10.
- `docs/specs/2026-11-08-week1-design.md` §4 gates (Gate 4 Channel health; Gate 5 Target verification; Gate 8 Compliance) and §5 UAE pack (allowed hours Mon–Fri 09:00–18:00 Asia/Dubai; WhatsApp and LinkedIn rules).
- Status: internal, authoritative for Paralax policy.

### [S48] Copywriter knowledge base v1.0
- `src/paralax/agents/copywriter/playbook/PLAYBOOK.md` and `SOURCES.md` (CW-017, CW-021, CW-024, CW-053–CW-055; conflicts C6, C8).
- Use: to stay consistent: Channel Operators enforce at send time what the Copywriter writes to.
