# Proxy Researcher playbook · Changelog

Format: `vMAJOR.MINOR · date · author`, followed by what changed and why. Locked-rule changes need a founder edit (MAJOR bump). Default changes approved through Gate 4 get a MINOR bump, plus the decision id.

## v1.2 · 10 Nov 2026 · mystery-shop fixes before live (owner, 10 Nov)
- New rule **PR-047**: `{listing}` is a real, specific listing read from the company's own site at send time (car year/make/model, flat building/area, named service); none found -> the enquiry is skipped and the reason recorded; the generic fills were removed from `defaults.yaml`.
- New rule **PR-048**: every script needs the owner's approval of its exact text (approval kind `enquiry_script`); A4 after-hours is off until the owner decides on evening enquiries.
- New scripts A2 (finance buyer), A3 (Gulf Arabic buyer), A4 (after-hours); A1, B1, C1, G1 are v2 (no generic fill; C1 and G1 reworded for a named service). Arabic closing line in Gulf Arabic; Arabic bot answer added.
- The truthful bot answer now says "an AI assistant helping a customer" (was "a buyer"), true for every script: tenants, patients and customers as well as car buyers; the Arabic answer says "زبون".
- An enquiry that ends with the bot / who-is-this disclosure flags the company (`research.disclosure_flagged`); the Copywriter's CW-065 then says the enquiry was ours.

## v1.1 · 10 Nov 2026 · Research Planner (owner decision M1)
- New rule **PR-046**: the Research Planner plans how to research each campaign (moment, methods with a reason each, sample size, cost, time, risks, Qualifier feeds) for any industry, from the approved brief, its new optional "How should we research?" field and this playbook. Cited to owner decision M1 (`docs/decisions/2026-11-09-owner-decisions.md`).
  - Owner instructions win; an instruction that breaks a locked rule is answered with the rule, the reason and the closest allowed alternative, never silently ignored.
  - The plan is a new approval kind (`research_plan`); research waits until it is approved. A re-plan that only uses methods already approved for the campaign is auto-approved.
  - New methods go through Gate 4 with the PR-045 fields; approved methods can be saved as defaults (policy).
  - Methods are run by name through a registry (`method_registry.py`); an unregistered planned method (e.g. `whatsapp_enquiry` before its module ships) records "method not available yet".
- PR-003: the industry table is now **worked examples and the fallback** (used as-is only without a model), not the decision.
- `defaults.yaml`: `methods.primary_per_industry` marked as examples/fallback; new `planner` block (plan approval locked, re-plan auto-approval, WhatsApp-enquiry industries, method profiles for cost/time/Qualifier feeds).
- No existing rule, example or test case changed meaning.

## v1.0 · 8 Nov 2026 · research sprint (Claude Code subagent)
- First version: 45 rules (PR-001 to PR-045), sources S1–S35, `defaults.yaml`, 10 good and 11 bad examples, and 29 test cases.
- Ported from DubiCars (`ScraperForClients/dubicars/analysis.py`):
  - the 09:00–21:00 Dubai working clock (every day)
  - the message kinds and auto-reply patterns
  - the human/bot decision order with "choose Human when unsure"
- New since DubiCars:
  - the UAE Friday prayer time of 12:45, in effect from 2 Jan 2026 ([S32])
  - per-company published hours ahead of default clocks (PR-020)
  - censoring of non-replies (PR-022)
  - the no-recording rule (PR-031)
  - the review minimum-n rules (PR-035)
  - the read-only booking check (PR-041)
- **Open conflicts flagged to founders (not yet resolved):**
  1. **Call recorder.** SOP Agent 4 lists "a call recorder" and "recordings" as evidence. PR-031 forbids recording staff, following MRS B44, ESOMAR (i) and UAE Decree-Law 34/2021 Art. 44, until legal review. Recording our own screen while showing the company's written chat is not affected.
  2. **"Average" vs median.** `PROJECT_CONTEXT.md` §1 says "126 minutes on average". The SOP and DubiCars data say *median*. Use "median".
  3. **"Your team took…" phrasing.** One enquiry is n = 1 (PR-015). Say "our enquiry waited…".
  4. **"Best price".** The DubiCars opening template asks for "your best price". PR-027 allows asking the price but not a discount or "best price", so the template must be edited before reuse.
