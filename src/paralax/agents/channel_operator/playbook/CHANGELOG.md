# Channel Operators playbook changelog

## v1.4 · 29 Nov 2026 · owner decision: email at the weekend, campaign weekly email number

- CO-006 windows: email may go out Saturday and Sunday 09:00-18:00 Dubai time too (owner decision 29 Nov 2026, replacing G6/G8's weekend ban for email only). WhatsApp and LinkedIn stay Monday-Friday. Enforced in the UAE pack (`weekend_channels`), the send planner and send gate 8.
- Email volume per campaign: the brief's "Emails a week" sets the campaign's daily email number (weekly / 7, rounded up); new inboxes no longer ask for a start and target, they sit at the 50-a-day ceiling and the campaign number decides how many actually go out (`orchestrator/pools.py`).

## v1.3 · 9 Nov 2026 · owner decisions G1–G2

- CO-057: the one Sales Navigator account may be the founder's own and may read within the cap and budget (G1); a search engine's preview of a profile is not a read (G2). (docs/decisions/2026-11-09-owner-decisions.md, part 4.)

## v1.2 · 9 Nov 2026 · owner decision: one Sales Navigator account sends and reads

**Trigger.** Owner decision of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3, F2–F3). CO-057's "sender accounts send only" conflicted with D1 (read profiles through our own accounts), and there is only one LinkedIn account.

- **CO-057 replaced** (locked): one real Sales Navigator account sends and reads inside one daily activity budget; Sales Navigator search and lead data first; full-profile reads only for approved targets who will be messaged, hard cap 50 per account per day shared by three agents; at the cap wait; after 24 hours blocked, one Gate 4 proposal for the Apify fallback; a second real account can take the reads later; the adapter reports the real Sales Navigator limits. No fake or dummy accounts, ever. Was: send only, up to 100 profile retrievals a day for sending needs.
- **CO-056** (locked): InMail only for Priority 1 people where a connection request isn't suitable, within the adapter-reported credit balance (unknown = none); plan each month against the balance.
- **Enforced in code**, not just here: `orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`; the health gate counts reads in the LinkedIn budget and blocks InMail outside these rules; the adapter registry wraps every profile reader.
- `defaults.yaml`: `max_profile_retrievals_per_day: 100` replaced by the locked budget and read-cap keys. Rubric H56 and H57 reworded.
- Playbook title now says v1.2 (v1.1 left the title at v1.0).

## v1.1 · 9 Nov 2026 · owner decisions

- CO-040: who may receive a WhatsApp first touch now follows the campaign owner switch `whatsapp_cold_first_touch` (default on = any verified number). One-to-one, text-only and team-number rules stay locked.
- Conflicts K1, K2 and K3: risk accepted by the owner, recorded as per-campaign switches (docs/decisions/2026-11-09-owner-decisions.md).

## v1.0 · 8 Nov 2026 · initial research sprint
- **PLAYBOOK.md**: 58 rules (CO-001 to CO-058). Pool and health (19): platform limits, target verification, suppression, banned-account threads, complaint-spike pool pause, allowed hours, requeue without burst, health states, measurement with minimum samples, throttle (halve), rest, resume, rotation by headroom, thread stickiness, jitter, raise proposals, capacity proposals, vendor watch, alerts and decision log. Email (20): main-domain ban, own-brand lookalikes, authentication, List-Unsubscribe, warm-up, pre-warmed ramp, starting volumes, ramp schedule, format, bounce classes and triggers, complaint triggers, the 0.3% line, deferrals, policy rejections, blocklists, placement tests, provider limits, Postmaster/FBL, domain durability. WhatsApp (11). LinkedIn (7). Incidents (1 rule + playbooks IR-1 to IR-7). Pre-send checklist. Conflicts K1 to K12 for the owner.
- **SOURCES.md**: 48 sources (S1 to S48), each with URL, what was taken, use and status. 33 primary reads, 8 partial, 5 secondary (S24 is primary for Microsoft 365, secondary for Exchange Online Plan 1), 2 internal.
- **defaults.yaml**: every default with its rule id; locked values listed for reference only.
- **pricing/providers.md**: 9 providers or products with price per inbox/domain, minimums, warm-up, vendor sending advice and lock-in, plus a worked +75/day comparison; unverified items listed.
- **examples/**: 10 good, 10 bad.
- **testset/**: 32 cases (14 locked), rubric with 7 general checks, 57 rule-level checks and 5 judge criteria, pass thresholds (hard 100%, judge mean ≥ 4.0, no item < 3).
- Paralax starting values (not platform numbers) are marked in the playbook and defaults; the Analyst recalibrates them from real results.
