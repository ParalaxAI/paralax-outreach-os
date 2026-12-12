# Sending limits are owner settings, set in the campaign builder (owner, 12 Dec 2026)

**Owner's words.** "We don't need that kind of hard limit to be set anywhere, not even on WhatsApp or email ...
they're going to vary depending on the campaign and what exactly we are doing. I should be able to decide those
when I'm building the campaign." Later: "eod i want to set limits during the platform only", with a recommended
value shown beside each field, and a choice per account between warm-up and full sending.

**Decision.**
- Every pace limit is a value the owner sets: warm-ups and daily volumes; LinkedIn invitations (day, week,
  waiting), profile reads (day, per company, days and hours, gap); WhatsApp messages per person; days and hours
  per channel; gaps between sends.
- Two kinds, both edited in the campaign builder's "Sending limits" card (and on Accounts):
  - **Account settings**, one set per account, shared by every campaign on it (LinkedIn judges the account, not
    the campaign): mode (warm-up / full sending / automatic), daily actions, the LinkedIn and email figures,
    WhatsApp new chats a day, the shortest gap between any two sends. Stored in `SendingAccount.config["limits"]`.
  - **Campaign settings**: days and hours per channel, gaps, WhatsApp messages per person, unanswered
    messages. Stored in `Campaign.options["limits"]`.
- Counts are shared: a campaign's numbers are checked against everything already sent from the account or to
  the person, across campaigns. Profile reads per company now count across campaigns (stricter than before).
- Unset = the old values, exactly. Each field shows "Recommended: X" with a reason; there is no upper limit in
  code, and above a known platform danger line the page warns and still saves.
- A campaign's own hours for a channel replace both the pack hours and the older send windows (CO-006,
  including the Friday prayer gap) for that channel.

**Still locked.** Every send inside 08:00-21:00 Dubai (UAE law; first messages outside 09:00-18:00 save with a
warning); STOP at any hour; do-not-contact; pause on any platform warning; evidence-only claims; saying it's
automated; `PARALAX_NEVER_SEND_FROM`; GO LIVE by an admin only and the go-live hold; the outbox's never-resend
rule; the WhatsApp 24-hour wait after a number (re)connects and the timelock; LinkedIn's own reported limits;
throttles and rests after a platform problem (the lower number holds until the account is healthy).

**Retired.** Gate 4 volume-raise proposals (CO-016 and the WhatsApp post-week-1 raise): the owner's value is the
raise. Raises already approved still apply. The "Skip warm-up" button of 688857d became the Mode control.

**Flag for the owner (SOP conflict).** The Channel Operator playbook (knowledge base) still says volume raises
are Gate 4 decisions. The code now follows this decision. The playbook was not edited, because editing it makes
a new playbook version that must pass its eval again; update it when the agent is next retrained.

Design: `docs/superpowers/specs/2026-12-12-campaign-limits-design.md`. Plan:
`docs/superpowers/plans/2026-12-12-campaign-limits.md`. Supersedes the per-account waiver in
`docs/decisions/2026-12-12-linkedin-warmup-skip.md`.
