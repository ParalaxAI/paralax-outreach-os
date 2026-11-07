# Report Builder playbook · Changelog

Format: `vMAJOR.MINOR · date · author`, followed by what changed and why. Locked-rule changes need a founder edit (MAJOR bump). Default changes approved through Gate 4 get a MINOR bump, plus the decision id.

## v1.0 · 8 Nov 2026 · research sprint (Claude Code subagent)
- First version: 28 rules (RB-001 to RB-028), sources S1–S18, `defaults.yaml`, 9 good and 10 bad examples, and 22 test cases.
- Key choices:
  - **Rank display by n** (RB-010): an ordinal plus a quartile band from n ≥ 10, a count for 5–9, and no rank below 5.
  - **Percentiles** only from n ≥ 20, as whole numbers (RB-011).
  - **The top group** is the top 10% from n ≥ 30, otherwise the top 3 (RB-008).
  - **Censored non-replies** rank last and stay in the median (RB-007).
  - **Peers stay anonymous** on prospect pages (RB-006, from Gate 6).
  - **Cost** is a labelled scenario estimate built from the company's own observed numbers (RB-018). Research multipliers are context only (RB-019).
- **Open points flagged to founders:**
  1. **Named peers.** The SOP says the page shows "how the best peers compare". Gate 6 forbids naming other campaign companies, so the best peers are shown **anonymously**. Confirm.
  2. **Median, not "on average".** `PROJECT_CONTEXT.md` §1 has the example "Your team took 126 minutes on average…". But 126 minutes is the *industry median*, not one dealer's average, so that sentence would fail RB-002 and RB-016. Use "median" and the company's own value.
  3. **Small campaigns.** The SOP requires a rank for every P1/P2 company. With fewer than 5 comparable peers, RB-010 shows no rank and returns the company to Agent 4. Small campaigns therefore need more peers measured (Market Mapper adjacent industries) before outreach.
  4. **No cost model.** There is no validated model of revenue lost per minute of delay for UAE dealers, clinics or brokers, so cost lines stay scenario ranges until clients share their own enquiry volumes. Learning those from replies is a possible later improvement, for the Analyst.
