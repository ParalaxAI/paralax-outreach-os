# Channel Operators playbook changelog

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
