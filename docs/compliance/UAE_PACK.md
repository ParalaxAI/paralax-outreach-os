# UAE compliance pack (Day 5, 10 Nov 2026)

**Status: provisional. This is our reading of the rules, not legal advice.** Every rule below is enforced in code. The open legal questions at the end are for the owner's lawyer before volume is scaled (BUILD_PLAN risk 6, owner decision D2).

Code: `src/paralax/compliance/uae.py` (hours, opt-out, platform rules; Gate 8), `src/paralax/compliance/lawful_basis.py` (PDPL record per lead), `src/paralax/services/retention.py` (6-month retention job), `src/paralax/services/erasure.py` (erasure on request).

## 1. Sending hours

### What the rules say

| Rule | Text we rely on | Source | Status |
|---|---|---|---|
| **Cabinet Resolution 56/2024** (telemarketing; in force 27 Aug 2024; penalties in Resolution 57/2024) | MoET: "Making phone calls must be made between 9 am to 6 pm." Law-firm summaries: the resolution also covers marketing text messages and marketing messages through social-media apps, needs consent for marketing via social media (Art. 4 per DLA Piper), and bars contacting numbers on the Do Not Call Register (DNCR). | [MoET announcement](https://www.moet.gov.ae/en/-/ministry-of-economy-and-telecommunications-and-digital-government-regulatory-authority-review-regulatory-legislations-in-organizing-operational-mechanisms-for-telemarketing-companies-in-the-uae-and-enhancing-consumer-protection-in-line-with-best-practices) (opened 10 Nov 2026); official text [uaelegislation.gov.ae 2519](https://uaelegislation.gov.ae/en/legislations/2519/download); [Legal 500 / Rouse](https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-telemarketing-regulations-introduced-in-uae); [DLA Piper](https://www.dlapiperdataprotection.com/countries/uae-general/law.html) | **Primary.** The English text of the resolution, published as a PDF on moet.gov.ae ([PDF](https://www.moet.gov.ae/documents/20121/0/English+%D9%82%D8%B1%D8%A7%D8%B1+%D9%85%D8%AC%D9%84%D8%B3+%D8%A7%D9%84%D9%88%D8%B2%D8%B1%D8%A7%D8%A1+%D8%B1%D9%82%D9%85+56+%D9%84%D8%B3%D9%86%D8%A9+2024+%D8%A8%D8%B4%D8%A7%D9%94%D9%86+%D8%AA%D9%86%D8%B8%D9%8A%D9%85+%D8%A7%D9%84%D8%AA%D8%B3%D9%88%D9%8A%D9%82+%D8%B9%D8%A8%D8%B1+%D8%A7%D9%84%D9%85%D9%83%D8%A7%D9%84%D9%85%D8%A7%D8%AA+%D8%A7%D9%84%D9%87%D8%A7%D8%AA%D9%81%D9%8A%D8%A9.pdf/8a81f5d0-ab74-b8a2-653b-657bf9b2544f), read 10 Nov 2026), says marketing calls only "from 9:00 am to 6:00 pm", and its definition of a marketing phone call includes "marketing text messages and marketing messages through social media applications". It sets no day, weekend or holiday limit. uaelegislation.gov.ae returned HTTP 403. |
| **TDRA Unsolicited Electronic Communications policy** (v1.1, 2022; the Mobile Marketing SMS policy, Resolution 17/2022) | No marketing SMS between 21:00 and 07:00. | Owner decisions G6/G8; Channel Operator SOURCES [S44] (via Al Tamimi); vendor guides ([Unifonic](https://www.unifonic.com/en/resources/navigating-uaes-sms-compliance-landscape-a-guide-for-businesses)) | **Secondary.** The official TDRA PDF was not opened. |
| **Weekends and Friday (owner decisions G6, 10 Nov 2026; email changed 29 Nov 2026)** | **No WhatsApp or LinkedIn messages of any kind on Saturday or Sunday**: not first messages, not follow-ups, not replies. **Email may go out on Saturday and Sunday, 09:00-18:00** (owner decision 29 Nov 2026; risk under open question Q3 accepted by the owner). First messages on Friday only before 11:30 (recipient's local time). Neither rule above sets a day limit, so this is etiquette and deliberately stricter. | `docs/decisions/2026-11-09-owner-decisions.md` | Owner decision |
| **Reply hours (owner decision G8, narrowed 10 Nov 2026)** | Replies to people who messaged us first may go out **Monday–Friday (Friday included) 09:00–21:00** Dubai time. A reply to a message that came in on the weekend (or at night) waits and goes out Monday from 09:00, **oldest first** (by when the person wrote), paced per sending number, never in a burst. Their message is still read, classified and handed to you at once. STOP is processed at any hour (it is not a send). | same | Owner decision |
| **Per-recipient WhatsApp cap (owner decision 10 Nov 2026)** | At most **1 WhatsApp message a day and 2 a rolling week to the same number**, counting first messages and follow-ups (from any lead, campaign or number of ours). Replies to someone who wrote to us are not counted and not capped. | same | Owner decision |

### What the code does (unchanged by this pack)

> Owner, 12 Dec 2026 (`docs/decisions/2026-12-12-campaign-limits.md`): the hours, days and per-person limits
> in these tables are now the **defaults** of each campaign's "Sending limits". A campaign may set its own, but
> every send stays inside 08:00–21:00 Dubai (TDRA), and first-message hours outside 09:00–18:00
> (Resolution 56/2024) save only with a warning.

| Message | Allowed | Where |
|---|---|---|
| First messages and follow-ups | **Mon–Fri 09:00–18:00 Asia/Dubai** (A2, provisional), plus G6 Friday-before-11:30 in the send planner | `UAE_RULES["allowed_hours"]`, `orchestrator/send_planner.py` |
| Replies to someone who wrote first | **Mon–Fri 09:00–21:00 Asia/Dubai** (G8 as narrowed); never Saturday or Sunday | `UAE_RULES["reply_hours"]` (a reply only counts when the lead actually wrote to us: `gates/runner.py`) |
| Replies that piled up over the weekend or night | Monday (next reply window) from 09:00, oldest first by when the person wrote, at least the follow-up gap (60–240 s, never under 20 s) between two messages from the same number | `orchestrator/send_planner.py` (`before_send`), shown by `paralax whatsapp-dry-run` |
| Same WhatsApp number, first messages + follow-ups | ≤ 1 a Dubai calendar day and ≤ 2 in any rolling 7 days; Gate 8 blocks `compliance:whatsapp_recipient_daily_cap` / `compliance:whatsapp_recipient_weekly_cap` | `UAE_RULES["whatsapp_recipient_cap"]`, `UAEPack._recipient_cap` |
| STOP / opt-out processing | Any hour, any day | `orchestrator/inbound.py` |

09:00–18:00 sits inside both Resolution 56/2024's window and TDRA's 07:00–21:00 SMS window. The 09:00–21:00 reply window sits inside TDRA's window but **outside** Resolution 56/2024's 18:00 close: see open question Q2.

## 2. PDPL lawful basis, one record per lead

Federal Decree-Law 45/2021 (PDPL) requires a clear purpose, data minimisation, limited storage and accountability; Art. 17 gives a right to object to direct marketing and Art. 15 a right to erasure (via [DLA Piper](https://www.dlapiperdataprotection.com/countries/uae-general/law.html), secondary).

**Stored per lead** (`lawful_basis_records`, migration `8c3b8de55a78`):
- lawful basis `legitimate_interest_b2b` (owner decision D3);
- purpose (B2B outreach about a short, evidence-based report on the company, and follow-up of replies);
- data categories (name and job title, business contact details by channel, professional profile link, public company information, messages exchanged);
- **the source and collection date of each contact point** (never the contact value itself);
- last contact, retention date (last contact + `RETENTION_MONTHS`), created at; erased at when the person is erased.

**When:** created with every new lead by an ORM flush hook (`db/hooks.py`), so no code path can skip it; refreshed (sources, last contact, retention date) when the lead moves to Contacted. Existing leads were backfilled by the migration. Shown on the lead page under **Details → Why we hold their data (PDPL record)**.

**Gate (locked, guardrail test):** Gate 8 blocks a **first message** to a lead with no record, an unknown basis, no purpose, or an erased record: `compliance:no_lawful_basis_record` (fail closed; no session or no lead also blocks).

## 3. Retention: 6 months after last contact

`services/retention.py`, job `retention.run` queued daily by the scheduler; `paralax retention --dry-run` lists who would be erased without changing anything.

- **Who:** people none of whose leads ever replied (no inbound message, no thread with an inbound time, no lead in Replied, Warm, Meeting booked, Proposal sent, Won or Lost), whose last contact is `RETENTION_MONTHS` (default **6**) months ago or more. A lead that was never contacted counts from when it was created. People who replied follow the Conversation Manager's lifecycle and are never touched.
- **What is erased: personal data only** (owner decision, 10 Nov 2026). Company-level contacts are business data and are kept: the main office line, role mailboxes (info@, sales@ ...), and the number the company publishes on its Google listing, listing page or website.
  - **Named person** (their own mobile and email, name, title, profile, person card, person findings, messages): erased through the same path as an erasure request (`services/erasure.erase`, reason `retention`). They are suppressed first by salted hash on every channel (kept forever, so they are never re-added), their leads go to Do-not-contact, pending jobs are cancelled, and the lawful-basis record is kept without its sources. A role mailbox or a number from the company's own phone list that sits on their record is kept and not suppressed.
  - **Company contact record:** kept, with one exception. **A sole owner's personal mobile used as the company number is personal data and is erased** (`erase_contact_point`; hash kept forever; removed from the company's phone list; messages to it scrubbed). Our rule: a WhatsApp/phone number that is a UAE mobile (+971 5x, 05x locally) on the company contact record, where the company has exactly one named person whose title says owner, founder or proprietor (English or Arabic). A Contact Finder flag (`details.personal` or `details.line_type: personal`) also counts as personal. Any other UAE mobile on a company record is treated as the business line.
- **Kept:** companies, company contact records and their leads, company-level findings, the anonymous history (ids, states, events). Suppression rows are never deleted.
- **Logged:** `retention.erased` per person, `contact_point.erased` + `retention.erased_line` per erased owner mobile, and `retention.run` per run. Idempotent: an erased person is skipped next time.

## 4. Open legal questions (for the lawyer)

1. **Q1. Does Resolution 56/2024 apply to B2B messages and to WhatsApp?** Its scope is "consumers"; summaries say it covers social-media messages. We apply it to every channel as if it applies (D2).
2. **Q2. Replies after 18:00 (G8).** Resolution 56/2024 has no stated carve-out for replies in a conversation the person started. We treat such replies as service rather than marketing and allow 09:00–21:00; that reading is ours.
3. **Q3. Weekdays.** One commentary describes 09:00–18:00 "on weekdays"; MoET's page states hours only. We send nothing at all on Saturday or Sunday (owner decision, 10 Nov 2026), so we are inside either reading.
4. **Q4. Consent vs legitimate interest.** DLA Piper reports that Resolution 56/2024 Art. 4 requires consent for marketing via social media, and the PDPL's Executive Regulations are not yet published. Our basis is B2B legitimate interest (D3). Is that enough for cold WhatsApp to a published business number?
5. **Q5. DNCR access.** Resolution 56/2024 bars numbers on the TDRA Do Not Call Register. We can only honour lists we can import (`paralax import-dnc`); we have no live DNCR lookup.
6. **Q6. Retention period and scope.** Six months after the last contact is our choice (storage limitation); the PDPL sets no fixed period. Owner decision (10 Nov): only personal data is erased; company-level business contacts (office line, role mailboxes, the number published on the company's listing or website) are kept. Please confirm: (a) business contact details of a company are outside the PDPL or may be kept on legitimate interest; (b) our "sole owner's personal mobile" rule (a UAE 05x mobile on the company record of a company whose only named person is the owner or founder, or a Contact Finder "personal" flag) is a fair way to find a personal number used as a company number; (c) keeping salted hashes of erased contacts forever, so they are never re-contacted, is acceptable.
7. **Q7. Official texts.** Resolution 56/2024's English text was read on moet.gov.ae (primary). The TDRA UEC policy v1.1 PDF ([tdra.gov.ae](https://tdra.gov.ae/-/media/About/regulations-and-ruling/EN/cellular-phone-spam-regulatory-policy-English.ashx)) was read by the 10 Nov research check (Art. 9.2.4: no marketing SMS 21:00–07:00) but is cited here as secondary until a human confirms it.
