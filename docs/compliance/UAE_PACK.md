# UAE compliance pack (Day 5, 10 Nov 2026)

**Status: provisional. This is our reading of the rules, not legal advice.** Every rule below is enforced in code. The open legal questions at the end are for the owner's lawyer before volume is scaled (BUILD_PLAN risk 6, owner decision D2).

Code: `src/paralax/compliance/uae.py` (hours, opt-out, platform rules; Gate 8), `src/paralax/compliance/lawful_basis.py` (PDPL record per lead), `src/paralax/services/retention.py` (6-month retention job), `src/paralax/services/erasure.py` (erasure on request).

## 1. Sending hours

### What the rules say

| Rule | Text we rely on | Source | Status |
|---|---|---|---|
| **Cabinet Resolution 56/2024** (telemarketing; in force 27 Aug 2024; penalties in Resolution 57/2024) | MoET: "Making phone calls must be made between 9 am to 6 pm." Law-firm summaries: the resolution also covers marketing text messages and marketing messages through social-media apps, needs consent for marketing via social media (Art. 4 per DLA Piper), and bars contacting numbers on the Do Not Call Register (DNCR). | [MoET announcement](https://www.moet.gov.ae/en/-/ministry-of-economy-and-telecommunications-and-digital-government-regulatory-authority-review-regulatory-legislations-in-organizing-operational-mechanisms-for-telemarketing-companies-in-the-uae-and-enhancing-consumer-protection-in-line-with-best-practices) (opened 10 Nov 2026); official text [uaelegislation.gov.ae 2519](https://uaelegislation.gov.ae/en/legislations/2519/download); [Legal 500 / Rouse](https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-telemarketing-regulations-introduced-in-uae); [DLA Piper](https://www.dlapiperdataprotection.com/countries/uae-general/law.html) | **Primary.** The English text of the resolution, published as a PDF on moet.gov.ae ([PDF](https://www.moet.gov.ae/documents/20121/0/English+%D9%82%D8%B1%D8%A7%D8%B1+%D9%85%D8%AC%D9%84%D8%B3+%D8%A7%D9%84%D9%88%D8%B2%D8%B1%D8%A7%D8%A1+%D8%B1%D9%82%D9%85+56+%D9%84%D8%B3%D9%86%D8%A9+2024+%D8%A8%D8%B4%D8%A7%D9%94%D9%86+%D8%AA%D9%86%D8%B8%D9%8A%D9%85+%D8%A7%D9%84%D8%AA%D8%B3%D9%88%D9%8A%D9%82+%D8%B9%D8%A8%D8%B1+%D8%A7%D9%84%D9%85%D9%83%D8%A7%D9%84%D9%85%D8%A7%D8%AA+%D8%A7%D9%84%D9%87%D8%A7%D8%AA%D9%81%D9%8A%D8%A9.pdf/8a81f5d0-ab74-b8a2-653b-657bf9b2544f), read 10 Nov 2026), says marketing calls only "from 9:00 am to 6:00 pm", and its definition of a marketing phone call includes "marketing text messages and marketing messages through social media applications". It sets no day, weekend or holiday limit. uaelegislation.gov.ae returned HTTP 403. |
| **TDRA Unsolicited Electronic Communications policy** (v1.1, 2022; the Mobile Marketing SMS policy, Resolution 17/2022) | No marketing SMS between 21:00 and 07:00. | Owner decisions G6/G8; Channel Operator SOURCES [S44] (via Al Tamimi); vendor guides ([Unifonic](https://www.unifonic.com/en/resources/navigating-uaes-sms-compliance-landscape-a-guide-for-businesses)) | **Secondary.** The official TDRA PDF was not opened. |
| **Weekends and Friday (owner decision G6)** | Planned first messages never go out on Saturday or Sunday; on Friday only before 11:30 (recipient's local time). Neither rule above sets a day limit, so this is etiquette and deliberately stricter. | `docs/decisions/2026-11-09-owner-decisions.md` | Owner decision |
| **Reply hours (owner decision G8)** | Replies to people who messaged us first may go out every day 09:00–21:00 Dubai time. STOP is processed at any hour (it is not a send). | same | Owner decision |

### What the code does (unchanged by this pack)

| Message | Allowed | Where |
|---|---|---|
| First messages and follow-ups | **Mon–Fri 09:00–18:00 Asia/Dubai** (A2, provisional), plus G6 Friday-before-11:30 in the send planner | `UAE_RULES["allowed_hours"]`, `orchestrator/send_planner.py` |
| Replies to someone who wrote first | **Every day 09:00–21:00 Asia/Dubai** (G8) | `UAE_RULES["reply_hours"]` (a reply only counts when the lead actually wrote to us: `gates/runner.py`) |
| STOP / opt-out processing | Any hour | `orchestrator/inbound.py` |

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
- **How:** the same path as an erasure request (`services/erasure.erase`, reason `retention`): suppressed first by salted hash on every channel (kept forever, so they are never re-added), personal data scrubbed, leads to Do-not-contact, pending jobs cancelled, the lawful-basis record kept without its sources.
- **Kept:** companies, company-level findings, the anonymous history (ids, states, events). Suppression rows are never deleted.
- **Logged:** `retention.erased` per person and `retention.run` per run. Idempotent: an erased person is skipped next time.

## 4. Open legal questions (for the lawyer)

1. **Q1. Does Resolution 56/2024 apply to B2B messages and to WhatsApp?** Its scope is "consumers"; summaries say it covers social-media messages. We apply it to every channel as if it applies (D2).
2. **Q2. Replies after 18:00 (G8).** Resolution 56/2024 has no stated carve-out for replies in a conversation the person started. We treat such replies as service rather than marketing and allow 09:00–21:00; that reading is ours.
3. **Q3. Weekdays.** One commentary describes 09:00–18:00 "on weekdays"; MoET's page states hours only. We send first messages Mon–Fri only, so we are inside either reading.
4. **Q4. Consent vs legitimate interest.** DLA Piper reports that Resolution 56/2024 Art. 4 requires consent for marketing via social media, and the PDPL's Executive Regulations are not yet published. Our basis is B2B legitimate interest (D3). Is that enough for cold WhatsApp to a published business number?
5. **Q5. DNCR access.** Resolution 56/2024 bars numbers on the TDRA Do Not Call Register. We can only honour lists we can import (`paralax import-dnc`); we have no live DNCR lookup.
6. **Q6. Retention period.** Six months after last contact is our choice (storage limitation); the PDPL sets no fixed period. Confirm, and confirm that keeping salted hashes of erased contacts (so they are never re-contacted) is acceptable.
7. **Q7. Official texts.** Resolution 56/2024's English text was read on moet.gov.ae (primary). The TDRA UEC policy v1.1 PDF ([tdra.gov.ae](https://tdra.gov.ae/-/media/About/regulations-and-ruling/EN/cellular-phone-spam-regulatory-policy-English.ashx)) was read by the 10 Nov research check (Art. 9.2.4: no marketing SMS 21:00–07:00) but is cited here as secondary until a human confirms it.
