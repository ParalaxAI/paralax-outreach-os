# Proxy Researcher playbook · Changelog

Format: `vMAJOR.MINOR · date · author`, followed by what changed and why. Locked-rule changes need a founder edit (MAJOR bump). Default changes approved through Gate 4 get a MINOR bump, plus the decision id.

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
